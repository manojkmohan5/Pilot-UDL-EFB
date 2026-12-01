"""WS3 API: compare two revisions, the block-level detail of one topic, the EFB-facing change
record (docs/shared-content-format.md, changes.json), and the review workflow with comments."""
from __future__ import annotations

from django.db import transaction
from django.db.models import Count
from django.shortcuts import get_object_or_404
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.authentication import SessionAuthentication
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from core import permissions, ssi
from core.audit import Action, record
from core.auth import ApiTokenAuthentication, IsConsumerOrUser
from core.models import Document, Revision
from core.resolve import resolve_node
from core.serializers import RevisionSerializer

from .compare import changes_record, get_comparison, topic_detail
from .keys import check_keys, load_key
from .models import Comment, ReviewDecision, ReviewMark
from .serializers import CommentSerializer, DecisionSerializer, NoteSerializer

KINDS = ("all", "added", "removed", "moved", "modified", "renumbered")


def _int_param(params, name: str, what: str) -> int:
    value = params.get(name)
    if value is None or value == "":
        raise ValidationError({name: [f"Give {what} as ?{name}=<number>."]})
    try:
        return int(value)
    except ValueError:
        raise ValidationError({name: [f"{name} must be a whole number ({what}); got {value!r}."]}) from None


def _revision(pk: int) -> Revision:
    return get_object_or_404(Revision.objects.select_related("document"), pk=pk)


def _pair(request, from_id: int, to_id: int) -> tuple[Revision, Revision]:
    """Two revisions of the same document, A older than B in the caller's eyes. An SSI manual is
    compared only for people cleared for SSI (core.ssi)."""
    if from_id == to_id:
        raise ValidationError({"to": ["Choose two different revisions: from and to are the same revision."]})
    rev_a, rev_b = _revision(from_id), _revision(to_id)
    if rev_a.document_id != rev_b.document_id:
        raise ValidationError({
            "to": [(
                f"Both revisions must belong to one document: from is {rev_a.document.doc_id}, "
                f"to is {rev_b.document.doc_id}. Choose a 'to' revision of {rev_a.document.doc_id}."
            )]
        })
    ssi.require_open(request, rev_a.document, rev_b, "compare its revisions")
    return rev_a, rev_b


def _matches(row: dict, q: str) -> bool:
    haystack = [row["node_id"]]
    for side in (row["a"], row["b"]):
        if side:
            haystack += [side["number"], side["title"]]
    return any(q in value.lower() for value in haystack)


class CompareView(APIView):
    @extend_schema(
        summary="Compare two revisions of a document",
        description=(
            "Topics and blocks matched by permanent id. Returns the counts per change kind, the block "
            "id lists, `label_only` (cross-reference labels that only show a new number) and `rows`, "
            "one per topic that is not unchanged, in the newer revision's order with removed topics "
            "placed after their nearest earlier surviving topic. `kind` filters rows by change kind; "
            "`q` filters by number, title or node id. 400 when the revisions are the same or belong "
            "to different documents."
        ),
        parameters=[
            OpenApiParameter("from", OpenApiTypes.INT, required=True, description="Older revision id"),
            OpenApiParameter("to", OpenApiTypes.INT, required=True, description="Newer revision id"),
            OpenApiParameter("kind", OpenApiTypes.STR, enum=KINDS, description="Row filter (default all)"),
            OpenApiParameter("q", OpenApiTypes.STR, description="Text filter on number, title or node id"),
        ],
        responses={200: OpenApiTypes.OBJECT},
    )
    def get(self, request):
        rev_a, rev_b = _pair(request, _int_param(request.query_params, "from", "the older revision's id"),
                             _int_param(request.query_params, "to", "the newer revision's id"))
        kind = request.query_params.get("kind") or "all"
        if kind not in KINDS:
            raise ValidationError({"kind": [f"kind must be one of: {', '.join(KINDS)}."]})
        q = (request.query_params.get("q") or "").strip().lower()

        result = dict(get_comparison(rev_a, rev_b))
        rows = [row for row in result["rows"] if row["kinds"] != ["unchanged"]]
        if kind != "all":
            rows = [row for row in rows if kind in row["kinds"]]
        if q:
            rows = [row for row in rows if _matches(row, q)]
        result["rows"] = rows
        return Response(result)


class TopicDetailView(APIView):
    @extend_schema(
        summary="Block-level differences in one topic",
        description=(
            "Every block of the topic in the newer revision's order, removed blocks after the block "
            "that preceded them, each with `change` (added, removed, modified, unchanged), both "
            "sides' text and content, and for modified blocks a `diff`: word-level for text, rows "
            "aligned for lists and tables, checks aligned by id, changed fields for MEL items."
        ),
        responses={200: OpenApiTypes.OBJECT},
    )
    def get(self, request, from_id: int, to_id: int, node_id: str):
        rev_a, rev_b = _pair(request, from_id, to_id)
        detail = topic_detail(rev_a, rev_b, node_id)
        if detail is None:
            raise NotFound(f"Topic {node_id} is in neither revision. Check the node id.")
        return Response(detail)


class KeyCheckView(APIView):
    @extend_schema(
        summary="Check this comparison against the client's answer key",
        description=(
            "When both revisions come from the client's sample set and the client gave a revision key "
            "for the pair (FM-S100 Rev 0 to 1, 1 to 2, 2 to 3), `available` is true and `rows` holds "
            "the seven categories with our count, theirs, `ok`, and the ids only one side has. "
            "Otherwise `available` is false and `rows` is empty."
        ),
        responses={200: OpenApiTypes.OBJECT},
    )
    def get(self, request, from_id: int, to_id: int):
        rev_a, rev_b = _pair(request, from_id, to_id)
        key = None
        if rev_a.source == Revision.Source.CLIENT and rev_b.source == Revision.Source.CLIENT:
            key = load_key(rev_a.document.doc_id, rev_a.number, rev_b.number)
        if key is None:
            return Response({"available": False, "rows": []})
        return Response({"available": True, "rows": check_keys(get_comparison(rev_a, rev_b), key)})


class ReviewMarksView(APIView):
    @extend_schema(
        summary="Your Reviewed ticks on this comparison",
        description=(
            "The node ids of the changed topics you ticked as reviewed in this comparison (from, to), "
            "oldest first. Ticks are each person's own progress; they are not audited."
        ),
        responses={200: OpenApiTypes.OBJECT},
    )
    def get(self, request, from_id: int, to_id: int):
        rev_a, rev_b = _pair(request, from_id, to_id)
        marks = ReviewMark.objects.filter(user=request.user, from_revision=rev_a, to_revision=rev_b).order_by("at", "id")
        return Response({"node_ids": list(marks.values_list("node_id", flat=True))})


class ReviewMarkView(APIView):
    def _pair_with_topic(self, request, from_id: int, to_id: int, node_id: str) -> tuple[Revision, Revision]:
        rev_a, rev_b = _pair(request, from_id, to_id)
        if not any(row["node_id"] == node_id for row in get_comparison(rev_a, rev_b)["rows"]):
            raise NotFound(f"Topic {node_id} is in neither revision. Check the node id.")
        return rev_a, rev_b

    @extend_schema(summary="Tick a topic as reviewed", request=None, responses={200: OpenApiTypes.OBJECT})
    def put(self, request, from_id: int, to_id: int, node_id: str):
        rev_a, rev_b = self._pair_with_topic(request, from_id, to_id, node_id)
        ReviewMark.objects.get_or_create(user=request.user, from_revision=rev_a, to_revision=rev_b, node_id=node_id)
        return Response({"node_id": node_id, "reviewed": True})

    @extend_schema(summary="Clear a topic's Reviewed tick", request=None, responses={200: OpenApiTypes.OBJECT})
    def delete(self, request, from_id: int, to_id: int, node_id: str):
        rev_a, rev_b = self._pair_with_topic(request, from_id, to_id, node_id)
        ReviewMark.objects.filter(user=request.user, from_revision=rev_a, to_revision=rev_b, node_id=node_id).delete()
        return Response({"node_id": node_id, "reviewed": False})


class ChangesView(APIView):
    """The node-level change record for pilot apps (EFB token or a signed-in person)."""

    authentication_classes = [ApiTokenAuthentication, SessionAuthentication]
    permission_classes = [IsConsumerOrUser]

    @extend_schema(
        summary="What changed between two released revisions (changes.json)",
        tags=["public"],
        description=(
            "Exactly the `changes.json` object of the shared content format agreed with Team 2 "
            "(docs/shared-content-format.md): "
            "camelCase keys, topics added, removed, moved, modified and renumbered, block ids added, "
            "removed and modified, and `labelOnly`. Revisions are given by number. Only released "
            "revisions: anything else is 404. Accepts an EFB token (Authorization: Bearer) or a session."
        ),
        parameters=[
            OpenApiParameter("doc", OpenApiTypes.STR, required=True, description="Document id, e.g. FM-S100"),
            OpenApiParameter("from", OpenApiTypes.INT, required=True, description="Older revision number"),
            OpenApiParameter("to", OpenApiTypes.INT, required=True, description="Newer revision number"),
        ],
        responses={200: OpenApiTypes.OBJECT},
    )
    def get(self, request):
        doc_id = (request.query_params.get("doc") or "").strip()
        if not doc_id:
            raise ValidationError({"doc": ["Give the document id as ?doc=<docId>, for example ?doc=FM-S100."]})
        from_n = _int_param(request.query_params, "from", "the older revision number")
        to_n = _int_param(request.query_params, "to", "the newer revision number")
        if from_n >= to_n:
            raise ValidationError({"to": ["to must be a later revision number than from."]})

        released = Revision.objects.select_related("document").filter(
            document__doc_id=doc_id, status=Revision.Status.RELEASED
        )
        found = {r.number: r for r in released.filter(number__in=(from_n, to_n))}
        missing = [n for n in (from_n, to_n) if n not in found]
        if missing:
            raise NotFound(f"{doc_id} has no released revision {missing[0]}.")
        if found[to_n].document.format != Document.Format.XML:
            raise NotFound(f"{doc_id} is a PDF-only document, so it has no node-level change record.")
        ssi.require_open(request, found[to_n].document, found[to_n], "read its change record")
        return Response(changes_record(found[from_n], found[to_n]))


# The review workflow. Each action locks the revision row, checks the rule in core.permissions,
# changes the status and writes the audit row in one transaction.

S = Revision.Status


def _locked(pk: int) -> Revision:
    """The revision row, locked for this transaction. Only that row: an upload to the same
    document does not wait for a review action."""
    return get_object_or_404(Revision.objects.select_for_update(of=("self",)).select_related("document"), pk=pk)


def _done(rev: Revision) -> Response:
    rev = Revision.objects.select_related("document", "author", "approved_by", "published_by").get(pk=rev.pk)
    return Response(RevisionSerializer(rev).data)


def _note(request, required: bool) -> str:
    data = NoteSerializer(data=request.data)
    data.is_valid(raise_exception=True)
    note = data.validated_data.get("note", "")
    if required and not note:
        raise ValidationError({"note": ["Write a note that says what has to change before this revision can be approved."]})
    return note


class SubmitView(APIView):
    @extend_schema(
        summary="Submit a draft for review",
        description="The document's owner contact (or an administrator) sends a draft to review. Audited as Submitted for review.",
        request=None, responses={200: RevisionSerializer},
    )
    def post(self, request, pk: int):
        with transaction.atomic():
            rev = _locked(pk)
            permissions.require(permissions.can_submit(request.user, rev))
            rev.status, rev.submitted_at, rev.submitted_by = S.REVIEW, timezone.now(), request.user
            rev.save(update_fields=["status", "submitted_at", "submitted_by"])
            record(Action.SUBMITTED, actor=request.user, revision=rev)
        return _done(rev)


class WithdrawView(APIView):
    @extend_schema(
        summary="Withdraw a revision from review",
        description="The author, the owner contact or an administrator takes a revision in review back to draft. Audited as Withdrawn from review.",
        request=None, responses={200: RevisionSerializer},
    )
    def post(self, request, pk: int):
        with transaction.atomic():
            rev = _locked(pk)
            permissions.require(permissions.can_withdraw(request.user, rev))
            rev.status, rev.submitted_at, rev.submitted_by = S.DRAFT, None, None
            rev.save(update_fields=["status", "submitted_at", "submitted_by"])
            record(Action.WITHDRAWN, actor=request.user, revision=rev)
        return _done(rev)


class ApproveView(APIView):
    @extend_schema(
        summary="Approve a revision in review",
        description=(
            "A reviewer, approver or administrator who is not the author approves. The revision waits "
            "for the publish step (WS4); nothing reaches pilots yet. Optional `note`, kept with the "
            "decision and in the audit trail."
        ),
        request=NoteSerializer, responses={200: RevisionSerializer},
    )
    def post(self, request, pk: int):
        with transaction.atomic():
            rev = _locked(pk)
            permissions.require(permissions.can_review(request.user, rev))
            note = _note(request, required=False)
            rev.status, rev.approved_at, rev.approved_by = S.APPROVED, timezone.now(), request.user
            rev.save(update_fields=["status", "approved_at", "approved_by"])
            ReviewDecision.objects.create(revision=rev, by=request.user, decision=ReviewDecision.Kind.APPROVED, note=note)
            record(Action.APPROVED, actor=request.user, revision=rev, detail=note)
        return _done(rev)


class RequestChangesView(APIView):
    @extend_schema(
        summary="Send a revision back to its owner with a note",
        description="A reviewer who is not the author returns the revision to draft. `note` is required: it says what to change.",
        request=NoteSerializer, responses={200: RevisionSerializer},
    )
    def post(self, request, pk: int):
        with transaction.atomic():
            rev = _locked(pk)
            permissions.require(permissions.can_review(request.user, rev))
            note = _note(request, required=True)
            rev.status, rev.submitted_at, rev.submitted_by = S.DRAFT, None, None
            rev.save(update_fields=["status", "submitted_at", "submitted_by"])
            ReviewDecision.objects.create(revision=rev, by=request.user, decision=ReviewDecision.Kind.CHANGES, note=note)
            record(Action.CHANGES_REQUESTED, actor=request.user, revision=rev, detail=note)
        return _done(rev)


class CommentsView(APIView):
    @extend_schema(
        summary="Comments on a revision",
        description="Oldest first. `node` limits them to one node id.",
        parameters=[OpenApiParameter("node", OpenApiTypes.STR, description="Only comments on this node id")],
        responses={200: CommentSerializer(many=True)},
    )
    def get(self, request, pk: int):
        rev = _revision(pk)
        ssi.require_open(request, rev.document, rev, "read its review comments")
        comments = Comment.objects.filter(revision=rev).select_related("author")
        node = (request.query_params.get("node") or "").strip()
        if node:
            comments = comments.filter(node_id=node)
        return Response(CommentSerializer(comments, many=True).data)

    @extend_schema(
        summary="Comment on a topic of a revision",
        description=(
            "Anyone signed in may comment while the revision is a draft or in review. `node_id` must "
            "be a node of this revision; `body` is 1 to 4000 characters. Audited as Commented."
        ),
        request=CommentSerializer, responses={201: CommentSerializer},
    )
    def post(self, request, pk: int):
        data = CommentSerializer(data=request.data)
        before = _revision(pk)  # checked outside the transaction, so a refusal's audit row is kept
        ssi.require_open(request, before.document, before, "comment on it")
        with transaction.atomic():
            rev = _locked(pk)
            permissions.require(permissions.can_comment(request.user, rev))
            data.is_valid(raise_exception=True)
            node_id = data.validated_data["node_id"].strip()
            if resolve_node(rev, node_id) is None:
                raise ValidationError({"node_id": [f"{node_id} is not a node of {rev}. Choose a topic from this revision."]})
            comment = Comment.objects.create(revision=rev, node_id=node_id, author=request.user, body=data.validated_data["body"])
            record(Action.COMMENTED, actor=request.user, revision=rev, node_id=node_id, detail=f"On {node_id}")
        return Response(CommentSerializer(comment).data, status=201)


class DecisionsView(APIView):
    @extend_schema(
        summary="Review decisions on a revision",
        description="Approvals and requests for changes, newest first, with the note and who decided.",
        responses={200: DecisionSerializer(many=True)},
    )
    def get(self, request, pk: int):
        rev = _revision(pk)
        ssi.require_open(request, rev.document, rev, "read its review decisions")
        return Response(DecisionSerializer(rev.review_decisions.select_related("by"), many=True).data)


# The review queue: what the signed-in person can act on, with the reasons for what they cannot.

def _decision(d) -> dict:
    return {"ok": d.ok, "why": d.why}


def _queue_items(user, revisions) -> list[dict]:
    revisions = list(revisions)
    counts = dict(
        Comment.objects.filter(revision__in=revisions).values("revision").annotate(n=Count("id")).values_list("revision", "n")
    )
    items = []
    for rev in revisions:
        data = RevisionSerializer(rev).data
        base = rev.baseline()
        data["document_title"] = rev.document.title
        data["baseline"] = {"id": base.pk, "label": base.display_label, "state": base.state} if base else None
        data["comment_count"] = counts.get(rev.pk, 0)
        data["can"] = {
            "submit": _decision(permissions.can_submit(user, rev)),
            "withdraw": _decision(permissions.can_withdraw(user, rev)),
            "review": _decision(permissions.can_review(user, rev)),
            "comment": _decision(permissions.can_comment(user, rev)),
        }
        items.append(data)
    return items


def _with_relations(qs):
    return qs.select_related("document", "document__owner_contact", "author", "approved_by", "published_by")


class QueueView(APIView):
    @extend_schema(
        summary="The review queue for the signed-in person",
        description=(
            "`in_review`: every revision waiting for review. `my_drafts`: drafts of documents this "
            "person is the owner contact for (administrators: every draft). `approved`: approved "
            "revisions waiting for the publish step. Each item is the revision plus `document_title`, "
            "`baseline` ({id, label, state} or null), `comment_count`, and `can`: for submit, withdraw, "
            "review and comment, {ok, why} computed for this person so the page can show the reason."
        ),
        responses={200: OpenApiTypes.OBJECT},
    )
    def get(self, request):
        user = request.user
        revisions = _with_relations(Revision.objects.all()).order_by("document__doc_id", "number")
        drafts = revisions.filter(status=S.DRAFT)
        if not user.is_admin_role:
            drafts = drafts.filter(document__owner_contact=user)
        return Response({
            "in_review": _queue_items(user, revisions.filter(status=S.REVIEW).order_by("submitted_at", "id")),
            "my_drafts": _queue_items(user, drafts),
            "approved": _queue_items(user, revisions.filter(status=S.APPROVED).order_by("approved_at", "id")),
        })


class ReviewRevisionView(APIView):
    @extend_schema(
        summary="One revision as the review page needs it",
        description="The same item as in the queue (baseline, comment_count, can) for any revision.",
        responses={200: OpenApiTypes.OBJECT},
    )
    def get(self, request, pk: int):
        rev = get_object_or_404(_with_relations(Revision.objects.all()), pk=pk)
        return Response(_queue_items(request.user, [rev])[0])
