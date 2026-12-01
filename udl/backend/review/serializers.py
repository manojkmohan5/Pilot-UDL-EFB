"""WS3 serializers. Revisions reuse core.serializers.RevisionSerializer."""
from rest_framework import serializers

from core.serializers import UserSerializer

from .models import Comment, ReviewDecision

MAX_TEXT = 4000


class CommentSerializer(serializers.ModelSerializer):
    author = UserSerializer(read_only=True)
    node_id = serializers.CharField(
        max_length=60, error_messages={"blank": "Choose the topic to comment on (node_id).", "required": "Give node_id: the topic to comment on."}
    )
    body = serializers.CharField(
        max_length=MAX_TEXT,
        trim_whitespace=True,
        error_messages={
            "blank": "Write the comment: body cannot be empty.",
            "required": "Write the comment in body.",
            "max_length": f"Shorten the comment to {MAX_TEXT} characters or fewer.",
        },
    )

    class Meta:
        model = Comment
        fields = ["id", "node_id", "author", "body", "created_at"]
        read_only_fields = ["id", "author", "created_at"]


class DecisionSerializer(serializers.ModelSerializer):
    by = UserSerializer(read_only=True)
    decision_label = serializers.CharField(source="get_decision_display", read_only=True)

    class Meta:
        model = ReviewDecision
        fields = ["id", "decision", "decision_label", "note", "by", "at"]
        read_only_fields = fields


class NoteSerializer(serializers.Serializer):
    note = serializers.CharField(
        required=False, allow_blank=True, max_length=MAX_TEXT, trim_whitespace=True,
        error_messages={"max_length": f"Shorten the note to {MAX_TEXT} characters or fewer."},
    )
