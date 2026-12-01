"""Fillable forms (the stakeholder's question 14): a form names its fields and the people it is
sent to; a submission is one filled-in copy, sent to those people and kept as it was sent."""
from __future__ import annotations

from django.db import models

from core.models import ApiToken, Document, User


class Form(models.Model):
    """A form people fill in and send to its recipients. `fields` is a list of
    {id, label, kind, required, help, choices} (forms.fields); ids stay the same when it is edited."""

    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    document = models.ForeignKey(
        Document, null=True, blank=True, on_delete=models.SET_NULL, related_name="forms",
        help_text="The manual the form belongs to, if any: it is listed on that manual's page",
    )
    fields = models.JSONField(default=list)
    next_field = models.PositiveIntegerField(
        default=1, help_text="The number the next new field's id takes (f1, f2, ...); an id is never used twice",
    )
    recipients = models.ManyToManyField(User, related_name="forms_received", help_text="Every submission is sent to these people")
    is_open = models.BooleanField(default=True, help_text="A closed form takes no submissions")
    created_by = models.ForeignKey(User, null=True, on_delete=models.SET_NULL, related_name="forms_created")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["title", "pk"]

    def __str__(self) -> str:
        return self.title


class Submission(models.Model):
    """One filled-in form. The title and fields are copied as they were when it was sent, so
    editing the form later never changes what someone sent. Only `handled_*` changes afterwards."""

    form = models.ForeignKey(Form, on_delete=models.PROTECT, related_name="submissions")
    form_title = models.CharField(max_length=200)
    fields = models.JSONField()
    answers = models.JSONField(help_text="{field id: value}; an optional field left empty is left out")
    submitted_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.PROTECT, related_name="form_submissions")
    via = models.ForeignKey(
        ApiToken, null=True, blank=True, on_delete=models.PROTECT, related_name="form_submissions",
        help_text="The pilot app that sent it for a pilot, if a pilot app did",
    )
    submitter_name = models.CharField(max_length=120, help_text="The person's name, or the name the pilot app gave")
    submitted_at = models.DateTimeField(auto_now_add=True)
    handled_at = models.DateTimeField(null=True, blank=True)
    handled_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    handled_note = models.TextField(blank=True)

    class Meta:
        ordering = ["-submitted_at", "-pk"]

    def __str__(self) -> str:
        return f"{self.form_title} from {self.submitter_name}"


class Recipient(models.Model):
    """One person a submission was sent to (the form's recipients when it was sent), and when they
    first opened it: a submission not opened yet is new in their inbox."""

    submission = models.ForeignKey(Submission, on_delete=models.CASCADE, related_name="sent_to")
    user = models.ForeignKey(User, on_delete=models.PROTECT, related_name="form_inbox")
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["pk"]
        constraints = [models.UniqueConstraint(fields=["submission", "user"], name="forms_one_row_per_recipient")]
