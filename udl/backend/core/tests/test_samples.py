"""The whole client sample set loads and matches the independently computed catalog."""
from datetime import date
import json

import pytest

from core.models import AuditEvent, Document, Node, Revision, User

pytestmark = pytest.mark.django_db


@pytest.fixture(scope="module")
def catalog(data_dir):
    return json.loads((data_dir / "catalog.json").read_text(encoding="utf-8"))


def test_all_documents_and_revisions_are_loaded(sample_set, catalog):
    loaded = {d.doc_id: sorted(r.number for r in d.revisions.all()) for d in Document.objects.all()}
    expected = {d["id"]: sorted(r["rev"] for r in d["revisions"]) for d in catalog["documents"]}
    assert loaded == expected  # 7 documents, 11 revisions including FOM 15 NOV 2026 and two bulletins


def test_counts_match_the_catalog_for_every_xml_revision(sample_set, catalog):
    for d in catalog["documents"]:
        for r in d["revisions"]:
            if "counts" not in r:
                continue
            rev = Revision.objects.get(document__doc_id=d["id"], number=r["rev"])
            assert rev.counts == r["counts"], f"{rev} counts"
            assert rev.nodes.count() == r["counts"]["chapters"] + r["counts"]["sections"] + r["counts"]["topics"]
            assert rev.blocks.count() == r["counts"]["blocks"]


def test_every_node_of_a_client_xml_revision_has_a_pdf_page(sample_set, catalog):
    for d in catalog["documents"]:
        for r in d["revisions"]:
            if r.get("pdf") and r.get("xml"):
                rev = Revision.objects.get(document__doc_id=d["id"], number=r["rev"])
                assert rev.pdf_pages == r["pdfPages"]
                assert not rev.nodes.filter(pdf_page__isnull=True).exists(), f"{rev} has unmapped nodes"
                sample = rev.nodes.filter(kind="topic").order_by("position")[5]
                assert r["pdfPage"][sample.node_id] == sample.pdf_page


def test_fm_s100_rev_2_is_in_force_and_rev_3_is_scheduled_for_1_december(sample_set):
    fm = Document.objects.get(doc_id="FM-S100")
    assert fm.in_force(date(2026, 11, 30)).number == 2
    assert fm.in_force(date(2026, 12, 1)).number == 3
    assert fm.revisions.get(number=3).state_given(fm.in_force(date(2026, 10, 2)), date(2026, 10, 2)) == "scheduled"


def test_team_test_revision_is_waiting_for_review(sample_set):
    rev = Revision.objects.get(document__doc_id="FOM", number=13)
    assert rev.status == "review" and rev.source == "team"
    assert rev.author.username == "alex.rivera" and rev.submitted_at is not None
    assert rev.pdf_pages == 0 and rev.baseline().number == 12


def test_bulletins_are_pdf_only_with_an_outline(sample_set):
    bul = Document.objects.get(doc_id="BUL-26-02")
    rev = bul.revisions.get()
    assert bul.format == "pdf" and bul.owner_department == "Sample Flight Standards"
    assert rev.display_label == "01 SEP 2026" and rev.label == "Issue 1" and rev.effective_date == date(2026, 9, 1)
    assert rev.pdf_pages == 9 and len(rev.outline) == 12 and rev.nodes.count() == 0


def test_owner_contacts_details_and_accounts(sample_set):
    fm, wom = Document.objects.get(doc_id="FM-S100"), Document.objects.get(doc_id="WOM")
    assert fm.owner_contact.username == "alex.rivera" and wom.owner_contact.username == "dana.brooks"
    assert fm.tags == ["Limitations", "Normal Procedures", "Systems"] and fm.next_review == date(2027, 7, 15)
    assert fm.ssi and not Document.objects.get(doc_id="MEL-S100").ssi
    assert set(User.objects.values_list("role", flat=True)) == {"owner", "reviewer", "approver", "admin"}


def test_imports_are_in_the_audit_trail(sample_set):
    assert AuditEvent.objects.filter(action="Imported").count() == 10
    assert AuditEvent.objects.filter(action="Submitted for review", doc_id="FOM", revision_number=13).exists()


def test_search_index_is_populated(sample_set):
    from django.contrib.postgres.search import SearchQuery

    rev = Revision.objects.get(document__doc_id="FM-S100", number=2)
    hits = rev.blocks.filter(search=SearchQuery("Ground Proximity Monitor", search_type="phrase", config="simple"))
    assert hits.exists() and all("Ground Proximity Monitor" in b.text for b in hits[:20])


def test_loading_again_is_a_no_op(sample_set):
    from core.samples import load_all

    before = Revision.objects.count(), Node.objects.count()
    load_all()
    assert (Revision.objects.count(), Node.objects.count()) == before
