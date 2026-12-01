from django.db import migrations


def release_what_was_delivered(apps, schema_editor):
    """A revision a consumer received before packages were released one by one counts as released to
    it, so its delivery stays consistent. Nothing else is released: an administrator chooses the rest.
    The audit trail records each of these releases."""
    Allocation = apps.get_model("release", "Allocation")
    Delivery = apps.get_model("release", "Delivery")
    AuditEvent = apps.get_model("core", "AuditEvent")
    have = set(Allocation.objects.values_list("revision_id", "consumer_id"))
    new = [d for d in Delivery.objects.select_related("revision__document", "consumer") if (d.revision_id, d.consumer_id) not in have]
    Allocation.objects.bulk_create([Allocation(revision_id=d.revision_id, consumer_id=d.consumer_id, released_at=d.delivered_at) for d in new])
    AuditEvent.objects.bulk_create([
        AuditEvent(
            action="Released to EFB",
            doc_id=d.revision.document.doc_id,
            revision_number=d.revision.number,
            detail=f"Released to {d.consumer.name}: it had received this revision before packages were released one by one",
        )
        for d in new
    ])


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0004_revision_submitted_by"),
        ("release", "0002_allocation"),
    ]

    operations = [
        migrations.RunPython(release_what_was_delivered, migrations.RunPython.noop),
    ]
