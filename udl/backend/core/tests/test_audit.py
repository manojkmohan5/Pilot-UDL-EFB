"""The audit trail cannot be edited or deleted, in Python or in SQL."""
import pytest
from django.db import DatabaseError, transaction

from core.audit import Action, record
from core.models import AuditEvent, Document, Revision


@pytest.fixture
def event(users):
    doc = Document.objects.create(doc_id="AUD-1", title="Audit doc", doc_type="FM")
    rev = Revision.objects.create(document=doc, number=1)
    return record(Action.UPLOADED, actor=users["alex.rivera"], revision=rev, detail="file.xml")


def test_record_captures_who_what_and_where(event, users):
    assert event.actor == users["alex.rivera"]
    assert (event.action, event.doc_id, event.revision_number, event.detail) == ("Uploaded", "AUD-1", 1, "file.xml")
    assert event.at is not None


def test_model_refuses_updates_and_deletes(event):
    event.detail = "changed"
    with pytest.raises(ValueError):
        event.save()
    with pytest.raises(ValueError):
        event.delete()


def test_database_refuses_updates_and_deletes(event):
    with pytest.raises(DatabaseError), transaction.atomic():
        AuditEvent.objects.filter(pk=event.pk).update(detail="changed")
    with pytest.raises(DatabaseError), transaction.atomic():
        AuditEvent.objects.filter(pk=event.pk).delete()
    assert AuditEvent.objects.get(pk=event.pk).detail == "file.xml"
