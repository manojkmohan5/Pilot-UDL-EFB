"""The chapter > section > topic tree of a revision, as the library (WS2) and the public API
(WS4) both show it."""
from __future__ import annotations

from collections import defaultdict

from django.db.models import Count

from .compliance import merged
from .models import Block, Revision


def build_tree(revision: Revision) -> list[dict]:
    """[{node_id, number, title, pdf_page, compliance, sections: [{..., topics: [{..., ssi, blocks, compliance_in}]}]}]

    `compliance` is the compliance tags written on each chapter, section and topic. A topic's
    `compliance_in` is every tag that applies to some of its content: written on it, its section,
    its chapter or one of its blocks (core.compliance)."""
    nodes = revision.nodes.order_by("position").values(
        "id", "node_id", "kind", "number", "title", "parent_id", "pdf_page", "ssi", "compliance"
    )
    block_counts = dict(Block.objects.filter(revision=revision).values_list("topic_id").annotate(n=Count("id")))
    block_tags: dict[int, list[str]] = defaultdict(list)
    tagged = Block.objects.filter(revision=revision).exclude(compliance=[]).order_by("topic_id", "position")
    for topic_pk, tags in tagged.values_list("topic_id", "compliance"):
        block_tags[topic_pk].extend(tags)
    by_pk: dict[int, dict] = {}
    parent_of: dict[int, int | None] = {}
    chapters: list[dict] = []
    for n in nodes:
        parent_of[n["id"]] = n["parent_id"]
        item = {
            "node_id": n["node_id"], "number": n["number"], "title": n["title"], "pdf_page": n["pdf_page"],
            "compliance": n["compliance"],
        }
        if n["kind"] == "chapter":
            item["sections"] = []
            chapters.append(item)
        elif n["kind"] == "section":
            item["topics"] = []
            by_pk[n["parent_id"]]["sections"].append(item)
        else:
            item["ssi"] = n["ssi"]
            item["blocks"] = block_counts.get(n["id"], 0)
            section = by_pk[n["parent_id"]]
            chapter = by_pk[parent_of[n["parent_id"]]]
            item["compliance_in"] = merged(chapter["compliance"], section["compliance"], n["compliance"], block_tags[n["id"]])
            section["topics"].append(item)
        by_pk[n["id"]] = item
    return chapters
