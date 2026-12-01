"""WS4 internal API, mounted at /api/release/: publishing, the releases list, the effective-date
tool, EFB consumers and deliveries, the client's deep-link samples and the audit trail, for the
signed-in screens. Keys are snake_case; what pilot apps read is in public.py."""
from __future__ import annotations

import json
from collections import defaultdict
from datetime import timedelta

from django.conf import settings
from django.db import connection, transaction
from django.db.models import Count, F, IntegerField, OuterRef, Prefetch, Q, Subquery
from django.db.models.functions import Coalesce
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_field
from rest_framework import serializers, status
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response
from rest_framework.views import APIView

from core import permissions, ssi
from core.audit import Action, record
from core.models import ApiToken, AuditEvent, Document, Revision
from core.serializers import RevisionSerializer

from . import handoff
from .format import day_param
from .models import Allocation, Delivery, deliver, release_to
from .package import outbox_file, outbox_folder, save_to_outbox

EFB = ApiToken.Kind.EFB


def _released():
    return Revision.objects.filter(status=Revision.Status.RELEASED, effective_date__isnull=False).select_related(
        "document", "author", "approved_by", "published_by"
    )


def _newest_first(revisions):
    """Newest publication first; revisions loaded already released (no publication) after them."""
    return revisions.order_by(F("published_at").desc(nulls_last=True), "-effective_date", "-number")


def _live(revisions) -> dict[int, Revision | None]:
    """{document pk: revision in force today}, from all the released revisions of each document."""
    by_document = defaultdict(list)
    for rev in revisions:
        by_document[rev.document_id].append(rev)
    return {pk: Document.in_force_from(revs) for pk, revs in by_document.items()}


def _decision(decision: permissions.Decision) -> dict:
    return {"ok": decision.ok, "why": decision.why}


@extend_schema(tags=["release"])
class ApprovedView(APIView):
    @extend_schema(
        summary="Approved revisions, ready to publish",
        description=(
            "`today` (the server's date, which decides scheduled or in force) and `revisions`: each approved revision "
            "with `publish` {ok, why} for the signed-in person, the earliest effective date it may take (the day after the "
            "latest effective date of the document's earlier releases), and those releases, so the page can say which "
            "revision stays in force until the chosen date."
        ),
        responses={200: OpenApiTypes.OBJECT},
    )
    def get(self, request):
        approved = Revision.objects.filter(status=Revision.Status.APPROVED).select_related(
            "document", "author", "approved_by", "published_by"
        )
        out = []
        for rev in approved.order_by(F("approved_at").asc(nulls_last=True), "document__doc_id", "number"):
            releases = list(rev.document.released().order_by("number"))
            previous = max((r.effective_date for r in releases if r.number < rev.number), default=None)
            out.append({
                **RevisionSerializer(rev).data,
                "title": rev.document.title,
                "publish": _decision(permissions.can_publish(request.user, rev)),
                # A revision is named by its effective date, so it must come after the one before it.
                "previous_effective_date": previous,
                "earliest_effective_date": previous + timedelta(days=1) if previous else None,
                "releases": [
                    {"id": r.pk, "number": r.number, "label": r.display_label, "effective_date": r.effective_date}
                    for r in releases
                ],
            })
        return Response({"today": timezone.localdate(), "revisions": out, "label_format": settings.REVISION_LABEL_FORMAT})


DATE_HELP = "Give the effective date as YYYY-MM-DD, for example 2026-11-15."


class PublishSerializer(serializers.Serializer):
    effective_date = serializers.DateField(
        error_messages={"required": DATE_HELP, "null": DATE_HELP, "invalid": DATE_HELP, "datetime": DATE_HELP}
    )


@extend_schema(tags=["release"])
class PublishView(APIView):
    @extend_schema(
        summary="Publish an approved revision with an effective date",
        description=(
            "Approvers and administrators. A date after today schedules the revision (the one in force stays until "
            "then); today or earlier puts it in force at once. The date may not be before the effective date of the "
            "document's latest earlier release. Audited as Scheduled or Published."
        ),
        request=PublishSerializer,
        responses={200: RevisionSerializer},
    )
    def post(self, request, pk: int):
        with transaction.atomic():
            rev = Revision.objects.select_for_update(of=("self",)).select_related("document").filter(pk=pk).first()
            if rev is None:
                raise NotFound(f"There is no revision {pk}.")
            # One publish per document at a time: the checks below read its other revisions.
            Document.objects.select_for_update().filter(pk=rev.document_id).first()
            permissions.require(permissions.can_publish(request.user, rev))
            body = PublishSerializer(data=request.data)
            body.is_valid(raise_exception=True)
            effective = body.validated_data["effective_date"]
            # An earlier release with a later date would come back into force on its date, and a
            # revision is named by its effective date, so two releases may not share one.
            earlier = rev.document.released().filter(number__lt=rev.number).order_by("-effective_date", "-number").first()
            if earlier and effective <= earlier.effective_date:
                raise ValidationError({"effective_date": [
                    f"This revision cannot take effect on or before {earlier.display_label}, the effective date of the "
                    f"revision before it. Choose {earlier.effective_date + timedelta(days=1)} or a later date."
                ]})
            scheduled = effective > timezone.localdate()
            stays = rev.document.in_force(effective - timedelta(days=1)) if scheduled else None
            rev.status = Revision.Status.RELEASED
            rev.effective_date = effective
            rev.published_at = timezone.now()  # full precision: two publishes in one second stay apart for pollers
            rev.published_by = request.user
            rev.save(update_fields=["status", "effective_date", "published_at", "published_by"])
            if scheduled:
                detail = f"Takes effect {effective}." + (f" The {stays.display_label} revision stays in force until then." if stays else "")
                record(Action.SCHEDULED, actor=request.user, revision=rev, detail=detail)
            else:
                record(Action.PUBLISHED, actor=request.user, revision=rev, detail=f"In force from {effective}.")
        rev = Revision.objects.select_related("document", "author", "approved_by", "published_by").get(pk=pk)
        return Response(RevisionSerializer(rev).data)


def _count_per_revision(model):
    """How many rows of `model` (Delivery or Allocation) each revision has for active consumers: a
    subquery each, so the two counts never multiply each other's rows."""
    rows = model.objects.filter(revision=OuterRef("pk"), consumer__is_active=True).values("revision").annotate(n=Count("pk")).values("n")
    return Coalesce(Subquery(rows, output_field=IntegerField()), 0)


@extend_schema(tags=["release"])
class ReleasesView(APIView):
    @extend_schema(
        summary="Released revisions, newest publication first",
        description=(
            "Each with `delivery` {delivered, consumers}: of the active EFB consumers it is released to, how many have "
            "it; and `package_url`. "
            "Revisions loaded already released (the client's samples) come after the published ones."
        ),
        parameters=[OpenApiParameter("doc", OpenApiTypes.STR, description="Only this document, e.g. FM-S100")],
        responses={200: OpenApiTypes.OBJECT},  # RevisionSerializer fields plus title, delivery and package_url
    )
    def get(self, request):
        rows = _released().annotate(
            delivered=_count_per_revision(Delivery), consumers=_count_per_revision(Allocation)
        )
        doc_id = (request.query_params.get("doc") or "").strip()
        if doc_id:
            rows = rows.filter(document__doc_id=doc_id)
        rows = list(_newest_first(rows))
        data = RevisionSerializer(rows, many=True, context={"live": _live(rows)}).data
        for item, rev in zip(data, rows, strict=True):
            item["title"] = rev.document.title
            item["delivery"] = {"delivered": rev.delivered, "consumers": rev.consumers}
            item["package_url"] = f"/api/public/revisions/{rev.pk}/package.zip"
            item["downloads_allowed"] = ssi.downloads_allowed(rev.document)
        return Response(data)


def _effective(doc: Document, on) -> dict:
    releases = doc.releases
    context = {"live": {doc.pk: Document.in_force_from(releases)}}
    then = Document.in_force_from(releases, on)
    later = sorted((r for r in releases if r.effective_date > on), key=lambda r: (r.effective_date, r.number))
    return {
        "document": {"id": doc.pk, "doc_id": doc.doc_id, "title": doc.title, "doc_type": doc.doc_type, "format": doc.format},
        "on": on,
        "in_force": RevisionSerializer(then, context=context).data if then else None,
        "upcoming": RevisionSerializer(later, many=True, context=context).data,
    }


@extend_schema(tags=["release"])
class EffectiveView(APIView):
    @extend_schema(
        summary="Which revision is in force on a date",
        description="For one document (`doc`) or every document: the revision in force on `on` and the ones scheduled after it. `state` stays today's.",
        parameters=[
            OpenApiParameter("doc", OpenApiTypes.STR, description="Document id; every document when left out"),
            OpenApiParameter("on", OpenApiTypes.DATE, description="YYYY-MM-DD; today when left out"),
        ],
        responses={200: OpenApiTypes.OBJECT},
    )
    def get(self, request):
        on = day_param(request.query_params)
        docs = Document.objects.prefetch_related(Prefetch("revisions", queryset=_released().order_by("number"), to_attr="releases"))
        doc_id = (request.query_params.get("doc") or "").strip()
        if not doc_id:
            return Response([_effective(doc, on) for doc in docs])
        doc = docs.filter(doc_id=doc_id).first()
        if doc is None:
            raise NotFound(f"There is no document {doc_id}.")
        return Response(_effective(doc, on))


def _packages(consumers: list[ApiToken]) -> dict[int, list[dict]]:
    """{consumer pk: the packages released to it, oldest release first, each with when it was delivered}."""
    got = {(d.revision_id, d.consumer_id): d.delivered_at for d in Delivery.objects.filter(consumer__in=consumers)}
    out: dict[int, list[dict]] = defaultdict(list)
    for a in Allocation.objects.filter(consumer__in=consumers).select_related("revision__document"):
        rev = a.revision
        out[a.consumer_id].append({
            "revision": rev.pk,
            "doc_id": rev.document.doc_id,
            "label": rev.display_label,
            "released_at": a.released_at,
            "delivered_at": got.get((rev.pk, a.consumer_id)),
            "download": rev.document.pilot_download,
        })
    return out


def _consumer_fields(token: ApiToken) -> dict:
    return {
        "id": token.pk,
        "name": token.name,
        "is_active": token.is_active,
        "created_at": token.created_at,
        "created_by": token.created_by.display_name if token.created_by else None,
        "last_used_at": token.last_used_at,
        # Never the key: its fingerprint, which Pilot EFB shows too, and whether it was sent to Pilot EFB.
        "fingerprint": handoff.fingerprint(token.token_hash),
        "handoff": handoff.state(token.pk),
    }


def _consumer(token: ApiToken) -> dict:
    """An EFB consumer, never its token, with the packages released to it."""
    packages = _packages([token])[token.pk]
    return {**_consumer_fields(token), "deliveries": sum(1 for p in packages if p["delivered_at"]), "packages": packages}


def _consumer_or_404(pk: int, *, lock: bool = False) -> ApiToken:
    tokens = ApiToken.objects.select_for_update() if lock else ApiToken.objects
    token = tokens.filter(kind=EFB, pk=pk).first()
    if token is None:
        raise NotFound(f"There is no EFB consumer {pk}.")
    return token


PACKAGES_HELP = "Choose the packages as a list of released revision ids, for example [12, 15]."
CHOOSE_ONE = "Choose at least one package to release."


@extend_schema_field({"type": "array", "items": {"type": "integer"}, "maxItems": 500})
class PackageIds(serializers.Field):
    """A list of revision ids, repeats dropped. Anything wrong is one plain message, never one per item."""

    default_error_messages = {
        "invalid": PACKAGES_HELP,
        "null": PACKAGES_HELP,
        "required": CHOOSE_ONE,
        "empty": CHOOSE_ONE,
        "too_many": "Choose 500 packages or fewer at a time.",
    }

    def __init__(self, *, allow_empty: bool = True, **kwargs):
        self.allow_empty = allow_empty
        super().__init__(**kwargs)

    def to_internal_value(self, data):
        if not isinstance(data, list):
            self.fail("invalid")
        if not data and not self.allow_empty:
            self.fail("empty")
        if len(data) > 500:
            self.fail("too_many")
        ids = []
        for item in data:
            if isinstance(item, str) and item.isascii() and item.isdigit() and len(item) <= 9:
                item = int(item)
            if isinstance(item, bool) or not isinstance(item, int) or not 1 <= item <= 2**31 - 1:
                self.fail("invalid")
            ids.append(item)
        return list(dict.fromkeys(ids))

    def to_representation(self, value):
        return value


def _released_revisions(ids: list[int]) -> list[Revision]:
    """The released revisions `ids` name, in document and number order; a 400 names the first id
    that is not a released revision."""
    found = {rev.pk: rev for rev in _released().filter(pk__in=ids)}
    missing = next((pk for pk in ids if pk not in found), None)
    if missing is not None:
        raise ValidationError({"revisions": [f"Revision {missing} is not released, so it cannot be sent to a consumer. Choose a package from the list."]})
    return sorted(found.values(), key=lambda rev: (rev.document.doc_id, rev.number))


class ConsumerSerializer(serializers.Serializer):
    name = serializers.CharField(
        max_length=120,
        error_messages={
            "required": "Give the consumer a name, for example Pilot EFB demo.",
            "blank": "Give the consumer a name, for example Pilot EFB demo.",
            "max_length": "Keep the name to 120 characters or fewer.",
        },
    )
    revisions = PackageIds(required=False, default=list)
    # Hold the new key for the Pilot EFB that runs with this server to collect (release/handoff.py).
    send_to_efb = serializers.BooleanField(default=False)


class ReleaseSerializer(serializers.Serializer):
    revisions = PackageIds(allow_empty=False)


@extend_schema(tags=["release"])
class ConsumersView(APIView):
    @extend_schema(
        summary="EFB consumers (pilot apps that read released content)",
        description=(
            "Approvers and administrators. Each consumer's name, state, dates, deliveries and `packages` (the released "
            "revisions released to it, with `delivered_at` or null), never its token; `manage` says whether this person "
            "may add consumers, release packages to them and deactivate them."
        ),
        responses={200: OpenApiTypes.OBJECT},
    )
    def get(self, request):
        permissions.require(permissions.can_see_consumers(request.user))
        tokens = list(ApiToken.objects.filter(kind=EFB).select_related("created_by").order_by("name", "pk"))
        packages = _packages(tokens)
        return Response({
            "consumers": [
                {**_consumer_fields(t), "deliveries": sum(1 for p in packages[t.pk] if p["delivered_at"]), "packages": packages[t.pk]}
                for t in tokens
            ],
            "manage": _decision(permissions.can_manage_consumers(request.user)),
            # Whether this server is paired with a Pilot EFB, so a new key can be sent to it (`send_to_efb`).
            "handoff_available": handoff.available(),
        })

    @extend_schema(
        summary="Add an EFB consumer and release packages to it",
        description=(
            "Administrators. Issues an efb token; the response carries it once (`token`) and it is never shown again. "
            "`revisions` (optional) are the released revisions to release to it at once; it picks up only what is released "
            "to it. `send_to_efb` true also holds the token, in this server's memory only, for the Pilot EFB paired with this "
            "server to collect (POST /api/public/handoff/); 400 when this server is not paired. Audited: the token, each "
            "package released, and the key sent."
        ),
        request=ConsumerSerializer,
        responses={201: OpenApiTypes.OBJECT},
    )
    def post(self, request):
        permissions.require(permissions.can_manage_consumers(request.user))
        if Document.objects.filter(ssi=True).exists():  # every pilot-app key reads every released manual, SSI too
            ssi.require_cleared(request.user, "add a pilot app, because its key can read SSI manuals")
        body = ConsumerSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        name = body.validated_data["name"]
        send = body.validated_data["send_to_efb"]
        if send and not handoff.available():
            raise ValidationError({"send_to_efb": [
                "This server was not started with a Pilot EFB to send keys to. Untick Send this key to Pilot EFB and copy the key instead."
            ]})
        revisions = _released_revisions(body.validated_data["revisions"])
        with transaction.atomic():
            if ApiToken.objects.filter(kind=EFB, is_active=True, name__iexact=name).exists():
                raise ValidationError({"name": [f"An active EFB consumer is already called {name}. Choose another name."]})
            token, plain = ApiToken.issue(name, EFB, created_by=request.user)
            record(Action.TOKEN_ISSUED, actor=request.user, detail=f"EFB consumer {name}")
            release_to(token, revisions, request.user)
        if send:  # after the commit, so the key works by the time Pilot EFB collects it
            handoff.offer(token, plain, request.user)
        response = Response({**_consumer(token), "token": plain}, status=status.HTTP_201_CREATED)
        response["Cache-Control"] = "no-store"  # the token is shown once and kept by no cache
        return response


@extend_schema(tags=["release"])
class DeactivateView(APIView):
    @extend_schema(
        summary="Deactivate an EFB consumer",
        description="Administrators. Its token stops working at once (401). Cannot be undone: issue a new consumer instead. Audited.",
        request=None,
        responses={200: OpenApiTypes.OBJECT},
    )
    def post(self, request, pk: int):
        permissions.require(permissions.can_manage_consumers(request.user))
        with transaction.atomic():
            token = _consumer_or_404(pk, lock=True)
            if token.is_active:
                token.is_active = False
                token.save(update_fields=["is_active"])
                record(Action.TOKEN_DEACTIVATED, actor=request.user, detail=f"EFB consumer {token.name}")
        handoff.forget(token)  # a deactivated key is never handed over
        return Response(_consumer(token))


@extend_schema(tags=["release"])
class ReleasePackagesView(APIView):
    @extend_schema(
        summary="Release packages to an EFB consumer",
        description=(
            "Administrators. `revisions`: released revisions to release to this consumer. One it has already is skipped. "
            "The consumer then picks them up (POST /api/public/pickup/) or acknowledges them. 409 for a deactivated "
            "consumer. Audited per package."
        ),
        request=ReleaseSerializer,
        responses={200: OpenApiTypes.OBJECT},
    )
    def post(self, request, pk: int):
        permissions.require(permissions.can_manage_consumers(request.user))
        body = ReleaseSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        revisions = _released_revisions(body.validated_data["revisions"])
        if any(r.document.ssi for r in revisions):
            ssi.require_cleared(request.user, "release an SSI manual to a pilot app")
        with transaction.atomic():
            token = _consumer_or_404(pk, lock=True)
            if not token.is_active:
                return Response(
                    {"detail": f"{token.name} is deactivated, so nothing more can be released to it. Add a new consumer instead."},
                    status=status.HTTP_409_CONFLICT,
                )
            added = release_to(token, revisions, request.user)
        return Response({**_consumer(token), "released": added})


@extend_schema(tags=["release"])
class SimulatePullView(APIView):
    @extend_schema(
        summary="Simulate a pull by an EFB consumer",
        description=(
            "Approvers and administrators. Acts as the consumer: every package released to it that it does not have yet, "
            "of a document set to automatic download, is acknowledged through the same path as POST /api/public/ack/, "
            "audited as a simulated pull. Packages of documents set to user download wait for the pilot to choose them; "
            "`waiting` counts them."
        ),
        request=None,
        responses={200: OpenApiTypes.OBJECT},
    )
    def post(self, request, pk: int):
        permissions.require(permissions.can_see_consumers(request.user))
        token = _consumer_or_404(pk)
        if not token.is_active:
            return Response({"detail": f"{token.name} is deactivated, so it cannot pull."}, status=status.HTTP_409_CONFLICT)
        delivered = 0
        pending = _released().filter(allocations__consumer=token).exclude(deliveries__consumer=token)
        automatic = pending.filter(document__pilot_download=Document.PilotDownload.AUTOMATIC)
        for rev in automatic.order_by("document__doc_id", "number"):
            delivered += deliver(rev, token, actor=request.user, how="simulated pull")[1]
        waiting = pending.filter(document__pilot_download=Document.PilotDownload.USER).count()
        return Response({"consumer": token.name, "delivered": delivered, "waiting": waiting})


KEY_HELP = "Paste the consumer's key: it was shown once when the consumer was added (Copy token)."


class PickupSerializer(serializers.Serializer):
    key = serializers.CharField(
        max_length=200,
        error_messages={"required": KEY_HELP, "blank": KEY_HELP, "null": KEY_HELP, "max_length": "That is longer than any key. " + KEY_HELP},
    )
    pick_up = serializers.BooleanField(default=False)
    # The packages the pilot chose. Left out, a pickup takes what the app downloads by itself: the
    # packages of documents set to automatic download.
    revisions = serializers.ListField(
        child=serializers.IntegerField(min_value=1), required=False, allow_empty=False, max_length=500,
        error_messages={"empty": "Choose at least one package, or leave revisions out to pick up the automatic ones."},
    )


def _size(path) -> int | None:
    try:
        return path.stat().st_size
    except FileNotFoundError:
        return None


def _pickup(consumer: ApiToken, problems: dict[int, str]) -> dict:
    """The packages released to `consumer`, by document and number: when each was released and
    delivered, and where its package is in the consumer's outbox (null until it is picked up)."""
    got = {d.revision_id: d.delivered_at for d in Delivery.objects.filter(consumer=consumer)}
    allocations = (
        Allocation.objects.filter(consumer=consumer, revision__in=_released())
        .select_related("revision__document")
        .order_by("revision__document__doc_id", "revision__number")
    )
    packages = []
    for a in allocations:
        rev = a.revision
        path = outbox_file(rev, consumer)
        size = _size(path)
        packages.append({
            "revision": rev.pk,
            "doc_id": rev.document.doc_id,
            "title": rev.document.title,
            "number": rev.number,
            "label": rev.display_label,
            "effective_date": rev.effective_date,
            "released_at": a.released_at,
            "delivered_at": got.get(rev.pk),
            "file": str(path) if size is not None else None,
            "size": size,
            "package_url": f"/api/public/revisions/{rev.pk}/package.zip",
            "downloads_allowed": ssi.downloads_allowed(rev.document),
            "download": rev.document.pilot_download,
            "problem": problems.get(rev.pk, ""),
        })
    waiting = sum(1 for p in packages if p["download"] == Document.PilotDownload.USER and not p["delivered_at"])
    return {
        "consumer": {"id": consumer.pk, "name": consumer.name},
        "folder": str(outbox_folder(consumer)),
        "packages": packages,
        "waiting": waiting,  # user-download packages the pilot has not chosen yet
    }


PICKUP_LOCK = 4471  # the namespace of the per-consumer pickup lock: pg_try_advisory_xact_lock(PICKUP_LOCK, consumer id)


def _pickup_lock(consumer: ApiToken) -> bool:
    """Take this consumer's pickup lock until the transaction ends; False when another pickup has it.
    A lock of its own, not the token's row, which every request with the key updates (last used)."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_try_advisory_xact_lock(%s, %s)", [PICKUP_LOCK, consumer.pk])
        return cursor.fetchone()[0]


@extend_schema(tags=["release"])
class PickupView(APIView):
    @extend_schema(
        summary="Show or pick up the packages released to a pilot app, with its key",
        description=(
            "Administrators, on the EFB pickup page. `key` is the consumer's key; it is sent in the body, "
            "never in an address. With `pick_up` false, lists the packages released to that consumer, each with its "
            "`download` (`automatic` or `user`); `waiting` counts the user-download ones not picked up yet. With `pick_up` "
            "true, also writes packages into the consumer's outbox folder on this server (replacing an earlier copy) and "
            "records each new delivery in this person's name; `delivered` counts the new ones. Which packages: the ones in "
            "`revisions` (ids of packages released to the consumer: the pilot's choice), or, when it is left out, those of "
            "documents set to automatic download, as the app takes them by itself. A package that cannot be built says "
            "why in its `problem` and is not delivered; the others still are. `folder` and `file` are paths on this server. "
            "409 while another pickup for the same consumer is running. Audited: each file written and each delivery."
        ),
        request=PickupSerializer,
        responses={200: OpenApiTypes.OBJECT},
    )
    def post(self, request):
        permissions.require(permissions.can_pick_up(request.user))
        body = PickupSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        consumer = ApiToken.objects.filter(kind=EFB, is_active=True, token_hash=ApiToken.hash(body.validated_data["key"])).first()
        if consumer is None:
            raise ValidationError({"key": [
                "United Document Library does not know this key, or its consumer is deactivated. Copy the key again with Copy token, "
                "or ask an administrator to add a new consumer."
            ]})
        consumer.touch()
        if not body.validated_data["pick_up"]:
            return Response(_pickup(consumer, {}))
        delivered, problems = 0, {}
        with transaction.atomic():
            if not _pickup_lock(consumer):
                return Response(
                    {"detail": f"A pickup for {consumer.name} is already running. Wait a moment, then pick up again."},
                    status=status.HTTP_409_CONFLICT,
                )
            if Allocation.objects.filter(consumer=consumer, revision__document__ssi=True).exists():
                ssi.require_cleared(request.user, "pick up SSI manuals for a pilot app")
            chosen = body.validated_data.get("revisions")
            allocations = Allocation.objects.filter(consumer=consumer, revision__in=_released()).select_related("revision__document")
            if chosen is None:  # what the app downloads by itself
                allocations = allocations.filter(revision__document__pilot_download=Document.PilotDownload.AUTOMATIC)
                how = "picked up on the EFB pickup page"
            else:  # the packages the pilot chose, whatever their setting
                allocations = allocations.filter(revision_id__in=chosen)
                how = "chosen on the EFB pickup page"
            allocations = list(allocations.order_by("revision__document__doc_id", "revision__number"))
            unknown = sorted(set(chosen or ()) - {a.revision_id for a in allocations})
            if unknown:
                raise ValidationError({"revisions": [
                    f"Package {unknown[0]} is not released to {consumer.name}. Choose from the packages listed for it."
                ]})
            for a in allocations:
                rev = a.revision
                try:
                    path = save_to_outbox(rev, consumer)
                except NotFound as missing:  # a stored file is gone: say so, and carry on with the others
                    problems[rev.pk] = f"{missing.detail} It was not picked up. Restore the file on the server, then pick up again."
                    continue
                record(Action.EXPORTED, actor=request.user, revision=rev, detail=f"{path.name} written to the outbox of {consumer.name}")
                delivered += deliver(rev, consumer, actor=request.user, how=how)[1]
        return Response({**_pickup(consumer, problems), "delivered": delivered})


def _cell(consumer: ApiToken, released: bool, delivery: Delivery | None) -> dict:
    return {
        "consumer": consumer.pk,
        "released": released,
        "delivered_at": delivery.delivered_at if delivery else None,
        "ahead": delivery.ahead if delivery else False,
    }


@extend_schema(tags=["release"])
class DistributionView(APIView):
    @extend_schema(
        summary="Which consumer has which released revision",
        description=(
            "Released revisions (newest publication first) by EFB consumers: per cell `released` (released to that "
            "consumer), `delivered_at` or null, and `ahead` when it arrived before its effective date."
        ),
        responses={200: OpenApiTypes.OBJECT},
    )
    def get(self, request):
        consumers = list(ApiToken.objects.filter(kind=EFB).order_by("name", "pk"))
        rows = list(_newest_first(_released()))
        got = {(d.revision_id, d.consumer_id): d for d in Delivery.objects.select_related("revision")}
        allocated = set(Allocation.objects.values_list("revision_id", "consumer_id"))
        data = RevisionSerializer(rows, many=True, context={"live": _live(rows)}).data
        return Response({
            "consumers": [{"id": c.pk, "name": c.name, "is_active": c.is_active} for c in consumers],
            "releases": [
                {
                    **item, "title": rev.document.title, "download": rev.document.pilot_download,
                    "deliveries": [_cell(c, (rev.pk, c.pk) in allocated, got.get((rev.pk, c.pk))) for c in consumers],
                }
                for item, rev in zip(data, rows, strict=True)
            ],
        })


@extend_schema(tags=["release"])
class SamplesView(APIView):
    @extend_schema(
        summary="The client's deep-link samples and annotation test cases",
        description="data/deep_link_samples.json and data/revision-keys/annotation_test_cases_Rev1_to_Rev2.json, as the client wrote them.",
        responses={200: OpenApiTypes.OBJECT},
    )
    def get(self, request):
        def read(name: str):
            try:
                return json.loads((settings.SAMPLE_DATA_DIR / name).read_text(encoding="utf-8"))
            except FileNotFoundError:
                raise NotFound(f"The client's sample file {name} is not on this server.") from None

        return Response({
            "deep_links": read("deep_link_samples.json"),
            "annotation_cases": read("revision-keys/annotation_test_cases_Rev1_to_Rev2.json"),
        })


class AuditPage(PageNumberPagination):
    page_size = 50


def _revision_labels(events) -> dict[tuple[str, int], str]:
    """The current name (effective date) of each revision a page of events mentions, one query.
    Events keep the revision's number, so history never has to change when a date is set."""
    pairs = {(e.doc_id, e.revision_number) for e in events if e.doc_id and e.revision_number is not None}
    if not pairs:
        return {}
    match = Q()
    for doc_id, number in pairs:
        match |= Q(document__doc_id=doc_id, number=number)
    return {(r.document.doc_id, r.number): r.display_label for r in Revision.objects.filter(match).select_related("document")}


def _event(event: AuditEvent, labels: dict[tuple[str, int], str] | None = None, hidden: set[str] | None = None) -> dict:
    actor = event.actor
    secret = bool(hidden) and event.doc_id in hidden
    label = None
    if event.revision_number is not None:
        label = (labels or {}).get((event.doc_id, event.revision_number)) or f"Rev {event.revision_number}"
    return {
        "id": event.pk,
        "revision_label": label,
        "at": event.at,
        "actor": {"id": actor.pk, "name": actor.display_name, "role": actor.role} if actor else None,
        "action": event.action,
        "doc_id": event.doc_id,
        "revision_number": event.revision_number,
        "node_id": "" if secret else event.node_id,
        "detail": "Hidden: an SSI manual. Only people cleared for SSI see the details." if secret else event.detail,
    }


@extend_schema(tags=["release"])
class AuditView(APIView):
    @extend_schema(
        summary="The audit trail, newest first",
        description=(
            "Append-only: entries can be filtered but never changed or removed. 50 per page. `actor` null is the "
            "system, or the machine named after `via` in `detail`."
        ),
        parameters=[
            OpenApiParameter("doc", OpenApiTypes.STR, description="Document id, e.g. FOM"),
            OpenApiParameter("action", OpenApiTypes.STR, description="One of GET /api/release/audit/actions/"),
            OpenApiParameter("actor", OpenApiTypes.INT, description="The person's user id"),
            OpenApiParameter("page", OpenApiTypes.INT, description="Page number, from 1"),
        ],
        responses={200: OpenApiTypes.OBJECT},
    )
    def get(self, request):
        params = request.query_params
        events = AuditEvent.objects.select_related("actor").order_by("-at", "-id")
        doc_id = (params.get("doc") or "").strip()
        if doc_id:
            events = events.filter(doc_id=doc_id)
        action = (params.get("action") or "").strip()
        if action:
            if action not in Action.ALL:
                raise ValidationError({"action": ["Choose one of the actions listed at /api/release/audit/actions/."]})
            events = events.filter(action=action)
        actor = (params.get("actor") or "").strip()
        if actor:
            if not (actor.isascii() and actor.isdigit() and len(actor) <= 9):
                raise ValidationError({"actor": ["Give the person's user id, a whole number, for example ?actor=4."]})
            events = events.filter(actor_id=int(actor))
        pages = AuditPage()
        page = pages.paginate_queryset(events, request, view=self)
        labels = _revision_labels(page)
        # What happened to an SSI manual (review notes, topic ids) is for people cleared for SSI.
        hidden = set() if request.user.ssi_cleared else set(Document.objects.filter(ssi=True).values_list("doc_id", flat=True))
        return pages.get_paginated_response([_event(e, labels, hidden) for e in page])


@extend_schema(tags=["release"])
class AuditActionsView(APIView):
    @extend_schema(summary="Every audit action", description="The values the `action` filter accepts.", responses={200: OpenApiTypes.OBJECT})
    def get(self, request):
        return Response(list(Action.ALL))
