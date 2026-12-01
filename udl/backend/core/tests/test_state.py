"""Effective dating: state is derived from dates, never stored."""
from datetime import date

import pytest

from core.models import Document, Revision

R = Revision.Status


@pytest.fixture
def doc(db):
    d = Document.objects.create(doc_id="TEST-1", title="Test manual", doc_type="FM", format="xml")
    for n, eff, status in [(1, date(2026, 1, 15), R.RELEASED), (2, date(2026, 7, 15), R.RELEASED), (3, date(2026, 12, 1), R.RELEASED), (4, None, R.DRAFT)]:
        Revision.objects.create(document=d, number=n, status=status, effective_date=eff, revision_date=eff)
    return d


def rev(doc, n):
    return doc.revisions.get(number=n)


def test_in_force_on_a_date(doc):
    assert doc.in_force(date(2026, 11, 30)).number == 2
    assert doc.in_force(date(2026, 12, 1)).number == 3
    assert doc.in_force(date(2026, 1, 14)) is None
    assert Document.in_force_from(list(doc.revisions.all()), date(2026, 6, 1)).number == 1


def test_states_given_the_live_revision(doc):
    live, today = rev(doc, 2), date(2026, 10, 2)
    assert rev(doc, 1).state_given(live, today) == "superseded"
    assert rev(doc, 2).state_given(live, today) == "in_force"
    assert rev(doc, 3).state_given(live, today) == "scheduled"
    assert rev(doc, 4).state_given(live, today) == "draft"
    assert [r.number for r in doc.upcoming(today)] == [3]


def test_scheduled_revision_takes_over_on_its_date_with_no_manual_step(doc):
    assert rev(doc, 3).state_given(doc.in_force(date(2026, 11, 30)), date(2026, 11, 30)) == "scheduled"
    assert rev(doc, 3).state_given(doc.in_force(date(2026, 12, 1)), date(2026, 12, 1)) == "in_force"
    assert rev(doc, 2).state_given(doc.in_force(date(2026, 12, 1)), date(2026, 12, 1)) == "superseded"


def test_baseline_is_the_revision_in_force_for_newer_work(doc):
    """A draft is compared against what pilots use today; a release against the one before it."""
    assert rev(doc, 4).baseline().number == doc.in_force().number
    assert rev(doc, 2).baseline().number == 1
    assert rev(doc, 1).baseline() is None


def test_ties_resolve_to_the_higher_number(doc):
    Revision.objects.create(document=doc, number=5, status=R.RELEASED, effective_date=date(2026, 7, 15))
    assert doc.in_force(date(2026, 8, 1)).number == 5
