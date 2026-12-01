"""WS4 data: which released revisions an administrator has released to which pilot app, and which
of them each pilot app has received. A consumer is an ApiToken of kind efb (core); there is no
second consumer model."""
from __future__ import annotations

from django.db import models, transaction
from django.utils import timezone
from rest_framework.exceptions import NotFound

from core.audit import Action, record
from core.models import ApiToken, Revision, User


class Allocation(models.Model):
    """A released revision an administrator has released to an EFB consumer. A consumer picks up
    and acknowledges only these. Never changed once written."""

    revision = models.ForeignKey(Revision, on_delete=models.CASCADE, related_name="allocations")
    consumer = models.ForeignKey(ApiToken, on_delete=models.CASCADE, related_name="allocations")
    released_at = models.DateTimeField(default=timezone.now)
    released_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["released_at", "pk"]
        constraints = [models.UniqueConstraint(fields=["revision", "consumer"], name="unique_allocation")]

    def __str__(self) -> str:
        return f"{self.revision} released to {self.consumer.name}"


def release_to(consumer: ApiToken, revisions: list[Revision], actor: User) -> int:
    """Release `revisions` to `consumer`; the ones it has already are skipped. Returns how many are
    new. Call inside a transaction holding the consumer's row (or with a consumer just created):
    each new one is audited."""
    have = set(Allocation.objects.filter(consumer=consumer).values_list("revision_id", flat=True))
    new = [rev for rev in dict.fromkeys(revisions) if rev.pk not in have]
    now = timezone.now()
    Allocation.objects.bulk_create([Allocation(revision=rev, consumer=consumer, released_at=now, released_by=actor) for rev in new])
    for rev in new:
        record(Action.RELEASED_TO_EFB, actor=actor, revision=rev, detail=f"Released to {consumer.name}")
    return len(new)


class Delivery(models.Model):
    """A released revision received by an EFB consumer, through its acknowledgement
    (POST /api/public/ack/), a pickup on its behalf (POST /api/release/pickup/) or a simulated pull.
    Only a revision released to the consumer (Allocation) is delivered. Never changed once written."""

    revision = models.ForeignKey(Revision, on_delete=models.CASCADE, related_name="deliveries")
    consumer = models.ForeignKey(ApiToken, on_delete=models.CASCADE, related_name="deliveries")
    delivered_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-delivered_at"]
        constraints = [models.UniqueConstraint(fields=["revision", "consumer"], name="unique_delivery")]

    def __str__(self) -> str:
        return f"{self.revision} to {self.consumer.name}"

    @property
    def ahead(self) -> bool:
        """Received before the revision's effective date."""
        return timezone.localtime(self.delivered_at).date() < self.revision.effective_date


def deliver(revision: Revision, consumer: ApiToken, actor, *, how: str = "") -> tuple[Delivery, bool]:
    """Record that `consumer` has `revision`: the acknowledgement, the pickup and the simulated pull
    all come here; `how` names a delivery a person made for the consumer. Idempotent: a repeat
    returns the first delivery and writes no second audit row. NotFound when the revision has not
    been released to the consumer."""
    if not Allocation.objects.filter(revision=revision, consumer=consumer).exists():
        raise NotFound(
            f"{revision.document.doc_id} {revision.display_label} has not been released to {consumer.name}. "
            "An administrator releases packages to it on the Distribution page of United Document Library."
        )
    with transaction.atomic():
        delivery, created = Delivery.objects.get_or_create(
            revision=revision, consumer=consumer, defaults={"delivered_at": timezone.now()}
        )
        if created:
            detail = f"Delivered to {consumer.name}"
            if revision.effective_date > timezone.localdate():
                detail += f" ahead of its effective date {revision.effective_date.isoformat()}"
            if how:
                detail += f" ({how})"
            record(Action.DELIVERED, actor=actor, revision=revision, detail=detail)
    return delivery, created
