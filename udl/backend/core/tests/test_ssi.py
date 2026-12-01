"""SSI protection (Next fixes, item 8): only people cleared for SSI open a manual marked SSI, each
opening and refusal is recorded, its PDF carries a watermark, and its downloads are off. Pilot apps
(EFB tokens) still receive it: the release package is how cleared pilots get their manuals."""
import pymupdf
import pytest
from rest_framework.test import APIClient

from core import ssi
from core.audit import Action
from core.models import ApiToken, AuditEvent, Document, Revision, User
from review.models import Comment

pytestmark = pytest.mark.django_db

REFUSED = (
    "FM-S100 contains sensitive security information (SSI). Only people cleared for SSI can open it. "
    "Ask the super admin to clear your account."
)


def rev(doc_id: str, number: int) -> Revision:
    return Revision.objects.select_related("document").get(document__doc_id=doc_id, number=number)


@pytest.fixture
def nora(users):
    """A document owner whose account is new, so not cleared for SSI."""
    user = User.objects.create_user("nora.new", password="Long-enough-pw-1", role=User.Role.OWNER, first_name="Nora", last_name="New")
    client = APIClient()
    client.force_authenticate(user)
    client.user = user
    return client


def events(action: str, username: str) -> int:
    return AuditEvent.objects.filter(action=action, actor__username=username).count()


def test_the_sample_accounts_are_cleared_and_new_accounts_are_not(sample_set, users, nora):
    assert all(user.ssi_cleared for user in users.values())
    assert nora.user.ssi_cleared is False
    assert APIClient().get("/api/auth/me/").json() == {"user": None}
    assert nora.get("/api/auth/me/").json()["user"]["ssi_cleared"] is False


def test_a_person_not_cleared_is_refused_an_ssi_manual_everywhere_and_the_refusal_is_recorded(sample_set, nora):
    fm2, fm3 = rev("FM-S100", 2), rev("FM-S100", 3)
    assert fm2.document.ssi
    urls = [
        f"/api/library/revisions/{fm2.pk}/tree/",
        f"/api/library/revisions/{fm2.pk}/topics/fm100-t0001/",
        f"/api/library/revisions/{fm2.pk}/pdf/",
        f"/api/library/revisions/{fm2.pk}/xml/",
        f"/api/review/compare/?from={fm2.pk}&to={fm3.pk}",
        f"/api/review/compare/{fm2.pk}/{fm3.pk}/topics/fm100-t0001/",
        f"/api/review/compare/{fm2.pk}/{fm3.pk}/reviewed/",
        f"/api/public/revisions/{fm2.pk}/",
        f"/api/public/revisions/{fm2.pk}/tree/",
        f"/api/public/revisions/{fm2.pk}/rendition.pdf",
        f"/api/public/revisions/{fm2.pk}/package.zip",
        "/api/public/documents/FM-S100/manifest/",
        "/api/public/resolve/?doc=FM-S100&node=fm100-p00673",
    ]
    for url in urls:
        r = nora.get(url)
        assert r.status_code == 403 and r.json()["detail"] == REFUSED, url
    # Recorded once: repeated refusals of one person for one manual within a minute collapse (no flooding).
    assert events(Action.SSI_ACCESS_REFUSED, "nora.new") == 1
    # The library still lists the manual and its details; only its content is closed.
    fm = next(d for d in nora.get("/api/documents/").json() if d["doc_id"] == "FM-S100")
    assert fm["ssi"] is True and fm["in_force"]["label"] == "15 JUL 2026"


def test_a_manual_not_marked_ssi_opens_for_everyone(sample_set, nora):
    plain = Document.objects.filter(ssi=False, format=Document.Format.XML).order_by("doc_id").first()
    revision = plain.revisions.order_by("-number").first()
    assert nora.get(f"/api/library/revisions/{revision.pk}/tree/").status_code == 200
    assert events(Action.SSI_ACCESS_REFUSED, "nora.new") == 0 and events(Action.SSI_VIEWED, "nora.new") == 0


def test_search_leaves_out_ssi_manuals_for_a_person_not_cleared(sample_set, client_as, nora):
    cleared = client_as("alex.rivera").get("/api/library/search/", {"q": "fm100-t0098", "scope": "all"}).json()
    assert {r["revision"]["doc_id"] for r in cleared["results"]} == {"FM-S100"}
    assert nora.get("/api/library/search/", {"q": "fm100-t0098", "scope": "all"}).json()["results"] == []


def test_a_cleared_person_opens_it_the_opening_is_recorded_once_and_the_pdf_is_watermarked(sample_set, client_as):
    alex = client_as("alex.rivera")
    fm2 = rev("FM-S100", 2)
    for _ in range(3):  # reading moves between topics: one record per half hour, not one per request
        assert alex.get(f"/api/library/revisions/{fm2.pk}/tree/").status_code == 200
    assert events(Action.SSI_VIEWED, "alex.rivera") == 1

    r = alex.get(f"/api/library/revisions/{fm2.pk}/pdf/")
    assert r.status_code == 200 and r["Content-Type"] == "application/pdf" and r["Content-Disposition"].startswith("inline")
    pdf = pymupdf.open(stream=r.content, filetype="pdf")
    assert pdf.page_count == fm2.pdf_pages
    assert "Alex Rivera · alex.rivera" in pdf[0].get_text() and "SSI" in pdf[0].get_text()
    event = AuditEvent.objects.get(action=Action.SSI_PDF_OPENED, actor__username="alex.rivera")
    assert (event.doc_id, event.revision_number, event.detail) == ("FM-S100", 2, "Watermarked for alex.rivera.")


def test_downloads_of_an_ssi_manual_are_off_and_a_setting_turns_them_back_on(sample_set, client_as, settings):
    alex = client_as("alex.rivera")
    fm2 = rev("FM-S100", 2)
    off = "Downloads are off for SSI manuals. Read it in the library; its PDF opens with a watermark."
    for url in (f"/api/library/revisions/{fm2.pk}/xml/", f"/api/public/revisions/{fm2.pk}/package.zip"):
        r = alex.get(url)
        assert r.status_code == 403 and r.json()["detail"] == off, url
    assert events(Action.SSI_DOWNLOAD_REFUSED, "alex.rivera") == 1  # two refusals in a minute: one row
    docs = {d["doc_id"]: d for d in alex.get("/api/documents/").json()}
    assert docs["FM-S100"]["downloads_allowed"] is False and docs["MEL-S100"]["downloads_allowed"] is True
    releases = {(r["doc_id"], r["number"]): r for r in alex.get("/api/release/releases/").json()}
    assert releases[("FM-S100", 2)]["downloads_allowed"] is False

    settings.SSI_DOWNLOADS_OFF = False
    assert alex.get(f"/api/library/revisions/{fm2.pk}/xml/").status_code == 200
    assert alex.get("/api/documents/").json()[0]["downloads_allowed"] is True


def test_pilot_apps_still_receive_ssi_manuals_unchanged(sample_set):
    consumer, token = ApiToken.issue("Pilot EFB SSI test", ApiToken.Kind.EFB)
    app = APIClient()
    app.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    fm2 = rev("FM-S100", 2)
    assert app.get(f"/api/public/revisions/{fm2.pk}/package.zip").status_code == 200
    r = app.get(f"/api/public/revisions/{fm2.pk}/rendition.pdf")
    assert r.status_code == 200 and b"".join(r.streaming_content) == fm2.pdf_file.open("rb").read()  # no watermark
    assert not AuditEvent.objects.filter(action__in=(Action.SSI_ACCESS_REFUSED, Action.SSI_PDF_OPENED)).exists()


def test_only_the_super_admin_clears_people_and_nobody_changes_their_own_clearance(sample_set, users, nora):
    boss = User.objects.create_user("super.test", password="Long-enough-pw-1", role=User.Role.SUPERADMIN, ssi_cleared=True)
    admin = APIClient()
    admin.force_authenticate(boss)

    r = admin.patch(f"/api/accounts/{nora.user.pk}/", {"ssi_cleared": True}, format="json")
    assert r.status_code == 200 and r.json()["ssi_cleared"] is True
    assert AuditEvent.objects.filter(action=Action.ACCOUNT_UPDATED, detail="nora.new: cleared for SSI").exists()
    nora.user.refresh_from_db()
    assert nora.get(f"/api/library/revisions/{rev('FM-S100', 2).pk}/tree/").status_code == 200

    r = admin.patch(f"/api/accounts/{boss.pk}/", {"ssi_cleared": False}, format="json")
    assert r.status_code == 400 and r.json() == {"ssi_cleared": ["You cannot change your own SSI clearance. Another super admin can."]}
    assert nora.patch(f"/api/accounts/{nora.user.pk}/", {"ssi_cleared": False}, format="json").status_code == 403

    made = admin.post("/api/accounts/", {
        "username": "omar.cleared", "first_name": "Omar", "last_name": "Cleared", "role": "reviewer", "password": "Long-enough-pw-1",
        "ssi_cleared": True,
    }, format="json")
    assert made.status_code == 201 and made.json()["ssi_cleared"] is True
    plain = admin.post("/api/accounts/", {
        "username": "pat.plain", "first_name": "Pat", "last_name": "Plain", "role": "reviewer", "password": "Long-enough-pw-1",
    }, format="json")
    assert plain.json()["ssi_cleared"] is False  # a new account is not cleared unless the super admin says so


def test_the_audit_trail_offers_the_ssi_actions(client_as, sample_set):
    actions = client_as("alex.rivera").get("/api/release/audit/actions/").json()
    assert {Action.SSI_VIEWED, Action.SSI_PDF_OPENED, Action.SSI_DOWNLOAD_REFUSED, Action.SSI_ACCESS_REFUSED} <= set(actions)


@pytest.fixture
def boss_not_cleared(users):
    user = User.objects.create_user("boss.uncleared", password="Long-enough-pw-1", role=User.Role.SUPERADMIN)
    client = APIClient()
    client.force_authenticate(user)
    return client


def test_people_not_cleared_cannot_open_the_manual_another_way(sample_set, users, nora, client_as):
    """The audit's routes round the rule: a pilot-app key, unmarking, review notes, the audit trail."""
    fm2, fom13 = rev("FM-S100", 2), rev("FOM", 13)
    admin = User.objects.create_user("ada.admin", password="Long-enough-pw-1", role=User.Role.ADMIN)
    as_admin = APIClient()
    as_admin.force_authenticate(admin)
    # Every pilot-app key reads every released manual, SSI ones too, so only someone cleared adds a pilot app,
    # with or without packages chosen for it.
    for body in ({"name": "Side door", "revisions": [fm2.pk]}, {"name": "Side door"}):
        r = as_admin.post("/api/release/consumers/", body, format="json")
        assert r.status_code == 403, body
        assert r.json()["detail"] == (
            "Only people cleared for SSI can add a pilot app, because its key can read SSI manuals. "
            "Ask the super admin to clear your account."
        )
    assert not ApiToken.objects.filter(name="Side door").exists()
    # Unmarking the manual would open it to everyone.
    r = as_admin.patch("/api/library/documents/FM-S100/details/", {"ssi": False}, format="json")
    assert r.status_code == 403 and "Only people cleared for SSI can change a manual's SSI marking" in r.json()["detail"]
    assert Document.objects.get(doc_id="FM-S100").ssi is True
    # Review comments and decisions of an SSI manual.
    for url in (f"/api/review/revisions/{fom13.pk}/comments/", f"/api/review/revisions/{fom13.pk}/decisions/"):
        assert nora.get(url).status_code == 403, url
    # The audit trail keeps what happened to an SSI manual, but not its details, from people not cleared.
    rows = nora.get("/api/release/audit/", {"doc": "FOM"}).json()["results"]
    assert rows and all(row["detail"].startswith("Hidden: an SSI manual") for row in rows)
    assert client_as("alex.rivera").get("/api/release/audit/", {"doc": "FOM"}).json()["results"][0]["detail"] != rows[0]["detail"]


def test_a_super_admin_not_cleared_cannot_grant_clearance_or_take_over_a_cleared_account(sample_set, users, boss_not_cleared):
    alex = users["alex.rivera"]
    r = boss_not_cleared.post(f"/api/accounts/{alex.pk}/password/", {"password": "Another-long-pw-9"}, format="json")
    assert r.status_code == 403 and "set the password of an account cleared for SSI" in r.json()["detail"]
    made = boss_not_cleared.post("/api/accounts/", {
        "username": "self.made", "first_name": "Self", "last_name": "Made", "role": "reviewer", "password": "Long-enough-pw-1",
        "ssi_cleared": True,
    }, format="json")
    assert made.status_code == 403 and not User.objects.filter(username="self.made").exists()


def test_a_topic_marked_ssi_in_a_manual_that_is_not_is_closed_and_left_out_of_search(sample_set, nora, client_as):
    plain = Document.objects.filter(ssi=False, format=Document.Format.XML).order_by("doc_id").first()
    revision = plain.revisions.order_by("-number").first()
    topic = revision.nodes.filter(kind="topic").order_by("position").first()
    topic.ssi = True
    topic.save(update_fields=["ssi"])
    r = nora.get(f"/api/library/revisions/{revision.pk}/topics/{topic.node_id}/")
    assert r.status_code == 403 and r.json()["detail"].startswith(f"This topic of {plain.doc_id} contains sensitive security information")
    assert client_as("alex.rivera").get(f"/api/library/revisions/{revision.pk}/topics/{topic.node_id}/").status_code == 200
    found = nora.get("/api/library/search/", {"q": topic.node_id, "scope": "all"}).json()["results"]
    assert all(r["node_id"] != topic.node_id for r in found)


def test_ssi_content_is_never_cached_and_other_machines_are_refused(sample_set, client_as):
    fm2 = rev("FM-S100", 2)
    assert client_as("alex.rivera").get(f"/api/library/revisions/{fm2.pk}/tree/")["Cache-Control"] == "no-store"
    consumer, token = ApiToken.issue("Oxygen SSI test", ApiToken.Kind.OXYGEN)
    oxygen = APIClient()
    oxygen.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    assert oxygen.get(f"/api/public/revisions/{fm2.pk}/tree/").status_code in (401, 403)


def person(username: str, role: str) -> APIClient:
    """A new account, so not cleared for SSI."""
    client = APIClient()
    client.force_authenticate(User.objects.create_user(username, password="Long-enough-pw-1", role=role))
    return client


REVIEW_REFUSED = "Only people cleared for SSI can review or approve an SSI manual. Ask the super admin to clear your account."


def test_people_not_cleared_cannot_review_comment_on_or_publish_an_ssi_manual(sample_set, client_as, nora):
    """core.permissions (rule 6): the review, the comments and the publishing of an SSI manual need clearance."""
    fom13 = rev("FOM", 13)
    assert fom13.document.ssi and fom13.status == Revision.Status.REVIEW
    reviewer = person("rita.reviewer", User.Role.REVIEWER)
    for action in ("approve", "request-changes"):
        r = reviewer.post(f"/api/review/revisions/{fom13.pk}/{action}/", {"note": "Looks fine."}, format="json")
        assert r.status_code == 403 and r.json()["detail"] == REVIEW_REFUSED, action
    # The queue gives the reason, so the page shows it next to the disabled buttons.
    entry = next(i for i in reviewer.get("/api/review/queue/").json()["in_review"] if i["id"] == fom13.pk)
    assert entry["can"]["review"] == {"ok": False, "why": REVIEW_REFUSED}
    assert entry["can"]["comment"]["ok"] is False and "cleared for SSI" in entry["can"]["comment"]["why"]

    # A comment is refused, and the refusal is kept in the audit trail.
    topic = fom13.nodes.filter(kind="topic").order_by("position").first().node_id
    r = nora.post(f"/api/review/revisions/{fom13.pk}/comments/", {"node_id": topic, "body": "A note."}, format="json")
    assert r.status_code == 403 and r.json()["detail"] == REFUSED.replace("FM-S100", "FOM")
    assert AuditEvent.objects.filter(action=Action.SSI_ACCESS_REFUSED, actor__username="nora.new", doc_id="FOM").count() == 1
    assert not Comment.objects.filter(revision=fom13, author__username="nora.new").exists()

    # Approved by a cleared reviewer, it waits for an approver; one who is not cleared cannot publish it.
    assert client_as("jordan.chen").post(f"/api/review/revisions/{fom13.pk}/approve/", {}, format="json").status_code == 200
    approver = person("olga.approver", User.Role.APPROVER)
    r = approver.post(f"/api/release/revisions/{fom13.pk}/publish/", {"effective_date": "2026-12-20"}, format="json")
    assert r.status_code == 403
    assert r.json()["detail"] == "Only people cleared for SSI can publish an SSI manual. Ask the super admin to clear your account."
    assert Revision.objects.get(pk=fom13.pk).status == Revision.Status.APPROVED


def test_a_refused_topic_change_is_kept_in_the_audit_trail(sample_set, nora):
    """The SSI check runs before the change's transaction, so rolling the change back keeps the refusal."""
    fm2 = rev("FM-S100", 2)
    r = nora.patch(f"/api/library/revisions/{fm2.pk}/topics/fm100-t0001/", {"title": "A new title"}, format="json")
    assert r.status_code == 403 and r.json()["detail"] == REFUSED
    assert events(Action.SSI_ACCESS_REFUSED, "nora.new") == 1


def test_a_pdf_that_cannot_take_its_watermark_is_not_served_and_no_opening_is_recorded(sample_set, client_as, monkeypatch):
    def broken(data, text):
        raise RuntimeError("cannot open the PDF")

    monkeypatch.setattr(ssi, "watermarked_pdf", broken)
    r = client_as("alex.rivera").get(f"/api/library/revisions/{rev('FM-S100', 2).pk}/pdf/")
    assert r.status_code == 404
    assert r.json()["detail"] == "This PDF cannot be opened to add its watermark. Ask an administrator to check the file."
    assert not AuditEvent.objects.filter(action=Action.SSI_PDF_OPENED).exists()


def test_the_migration_clears_active_accounts_only(db):
    """Accounts made before SSI clearance existed keep their access; a disabled one does not get it back."""
    from importlib import import_module

    from django.apps import apps

    migration = import_module("core.migrations.0006_user_ssi_cleared")
    active = User.objects.create_user("on.duty", password="Long-enough-pw-1", role=User.Role.OWNER)
    disabled = User.objects.create_user("off.duty", password="Long-enough-pw-1", role=User.Role.OWNER, is_active=False)
    migration.clear_existing_accounts(apps, None)
    active.refresh_from_db()
    disabled.refresh_from_db()
    assert active.ssi_cleared is True and disabled.ssi_cleared is False
