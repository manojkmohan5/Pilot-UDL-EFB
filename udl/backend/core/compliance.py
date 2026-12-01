"""Compliance tags: filterable compliance (the stakeholder's question 13).

A manual's XML may carry `compliance="IOSA ETOPS"` on a chapter, section, topic or block (UDL's
extension of the sample schema; core.fltpub reads it). A tag applies to everything inside the
element it is written on, so a tag on a chapter applies to every topic and block in that chapter.
Tags are not content: they never change a canon hash, so they never show as a text change.

Each element stores only the tags written on it (Node.compliance, Block.compliance); these helpers
work out which content a tag applies to.
"""
from __future__ import annotations

from django.db.models import Exists, OuterRef, Q

from .models import Block


def merged(*groups: list[str]) -> list[str]:
    """The tags of several elements, outermost first, each once."""
    return list(dict.fromkeys(tag for group in groups for tag in group))


def applies_to_block(tag: str) -> Q:
    """For Block queries: the blocks the tag applies to (written on the block, its topic, its
    section or its chapter)."""
    return (
        Q(compliance__contains=[tag])
        | Q(topic__compliance__contains=[tag])
        | Q(topic__parent__compliance__contains=[tag])
        | Q(topic__parent__parent__compliance__contains=[tag])
    )


def applies_to_topic(tag: str) -> Q:
    """For topic Node queries: topics with content the tag applies to (written on the topic, its
    section or its chapter, or on one of its blocks)."""
    tagged_block = Block.objects.filter(topic=OuterRef("pk"), compliance__contains=[tag])
    return (
        Q(compliance__contains=[tag])
        | Q(parent__compliance__contains=[tag])
        | Q(parent__parent__compliance__contains=[tag])
        | Q(Exists(tagged_block))
    )


def applies_to_node(tag: str) -> Q:
    """For chapter and section Node queries: written on the node or on the chapter above it."""
    return Q(compliance__contains=[tag]) | Q(parent__compliance__contains=[tag])
