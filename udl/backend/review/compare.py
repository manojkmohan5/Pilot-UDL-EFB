"""The compare engine: what changed between two revisions of a document, topic by topic and
block by block. The rules are the client's, confirmed against their answer keys:

- Topics and blocks are matched by permanent id, never by number.
- A block is modified when its canonical hash differs. Same hash but different text means a
  cross-reference label only shows a new number: counted in `label_only`, not a change.
- A topic is moved when its parent section's id differs, and modified when its title, its SSI
  flag or its ordered list of block ids differ, or any of its blocks is modified. A topic that
  is neither but has a new number is renumbered.
- A hint, never a change: a removed and an added topic whose text is at least 80% the same are
  listed in `possible_moves`, because an author may have re-created the text under a new id.
  The ids still decide; compare counts them as one removed and one added topic.
"""
from __future__ import annotations

import time
from difflib import SequenceMatcher

from django.utils import timezone

from core.models import Block, Node, Revision

from .diff import block_diff
from .models import Comparison

# Raise when a rule in compare() changes: comparisons cached by an older engine are recomputed.
ENGINE_VERSION = 2  # 2: chapters on rows, possible_moves


def _revision_info(rev: Revision) -> dict:
    return {
        "id": rev.pk,
        "doc_id": rev.document.doc_id,
        "number": rev.number,
        "label": rev.display_label,
        "content_version": rev.content_version,
    }


def _load(rev: Revision) -> tuple[dict, dict]:
    """Topics keyed by node_id (in position order) and blocks keyed by block_id, two queries."""
    nodes = list(
        Node.objects.filter(revision=rev)
        .order_by("position")
        .values("id", "node_id", "kind", "number", "title", "parent_id", "ssi")
    )
    by_pk = {n["id"]: n for n in nodes}
    topics = {}
    for n in nodes:
        if n["kind"] != Node.Kind.TOPIC:
            continue
        parent = by_pk.get(n["parent_id"])
        chapter = by_pk.get(parent["parent_id"]) if parent else None
        n["section_id"] = parent["node_id"] if parent else None
        n["section"] = f'{parent["number"]} {parent["title"]}' if parent else ""
        n["chapter"] = f'{chapter["number"]} {chapter["title"]}' if chapter else ""
        n["block_ids"] = []
        topics[n["node_id"]] = n
    topic_of = {n["id"]: n["node_id"] for n in topics.values()}

    blocks = {}
    for b in (
        Block.objects.filter(revision=rev)
        .order_by("topic__position", "position")
        .values("block_id", "topic_id", "text", "canon_hash")
    ):
        topic_id = topic_of[b["topic_id"]]
        topics[topic_id]["block_ids"].append(b["block_id"])
        blocks[b["block_id"]] = b
    return topics, blocks


def _side(t: dict) -> dict:
    return {"number": t["number"], "title": t["title"], "section": t["section"], "chapter": t["chapter"]}


SIMILAR = 0.8  # share of words in common, in order, for a removed and an added topic to be flagged
MAX_PAIRS = 20000  # beyond this many removed x added pairs the check is skipped and says so
TIME_BUDGET = 2.0  # seconds; past it the check stops and says it is incomplete


def _words(topic: dict, blocks: dict) -> list[str]:
    return " ".join(blocks[block_id]["text"] for block_id in topic["block_ids"]).lower().split()


def possible_moves(removed: list[dict], blocks_a: dict, added: list[dict], blocks_b: dict) -> tuple[list[dict], dict]:
    """Removed and added topics that share at least SIMILAR of their words, best pairs first,
    each topic in one pair at most. Returns the pairs and what was checked."""
    checked = {"removed": len(removed), "added": len(added), "complete": len(removed) * len(added) <= MAX_PAIRS}
    if not removed or not added or not checked["complete"]:
        return [], checked
    words_a = [(topic, _words(topic, blocks_a)) for topic in removed]
    found = []
    matcher = SequenceMatcher(None, autojunk=False)
    deadline = time.perf_counter() + TIME_BUDGET
    for topic_b in added:
        if time.perf_counter() > deadline:
            checked["complete"] = False
            break
        words_b = _words(topic_b, blocks_b)
        if not words_b:
            continue
        matcher.set_seq2(words_b)  # b is indexed once and compared with every removed topic
        for topic_a, wa in words_a:
            if not wa:
                continue
            matcher.set_seq1(wa)
            if matcher.real_quick_ratio() < SIMILAR or matcher.quick_ratio() < SIMILAR:
                continue
            ratio = matcher.ratio()
            if ratio >= SIMILAR:
                found.append((ratio, topic_a, topic_b))
    found.sort(key=lambda item: (-item[0], item[1]["node_id"], item[2]["node_id"]))
    used_a, used_b, pairs = set(), set(), []
    for ratio, topic_a, topic_b in found:
        if topic_a["node_id"] in used_a or topic_b["node_id"] in used_b:
            continue
        used_a.add(topic_a["node_id"])
        used_b.add(topic_b["node_id"])
        pairs.append({
            "removed": topic_a["node_id"],
            "added": topic_b["node_id"],
            "similarity": round(ratio, 2),
            "a": _side(topic_a),
            "b": _side(topic_b),
        })
    return pairs, checked


def compare(rev_a: Revision, rev_b: Revision) -> dict:
    """Compare revision A (older) with revision B (newer). See the module docstring for rules."""
    topics_a, blocks_a = _load(rev_a)
    topics_b, blocks_b = _load(rev_b)

    blocks = {"added": [], "removed": [], "modified": []}
    label_only = 0
    for block_id, b in blocks_b.items():
        a = blocks_a.get(block_id)
        if a is None:
            blocks["added"].append(block_id)
        elif a["canon_hash"] != b["canon_hash"]:
            blocks["modified"].append(block_id)
        elif a["text"] != b["text"]:
            label_only += 1
    blocks["removed"] = [block_id for block_id in blocks_a if block_id not in blocks_b]
    modified_blocks = set(blocks["modified"])

    topics = {"added": [], "removed": [], "modified": [], "moved": [], "renumbered": []}
    rows_b = []
    for node_id, b in topics_b.items():
        a = topics_a.get(node_id)
        if a is None:
            topics["added"].append({"id": node_id, "number": b["number"], "title": b["title"]})
            rows_b.append({"node_id": node_id, "kinds": ["added"], "a": None, "b": _side(b)})
            continue
        kinds = []
        if a["section_id"] != b["section_id"]:
            kinds.append("moved")
            topics["moved"].append({"id": node_id, "from": a["number"], "to": b["number"], "title": b["title"]})
        if (
            a["title"] != b["title"]
            or a["ssi"] != b["ssi"]
            or a["block_ids"] != b["block_ids"]
            or any(block_id in modified_blocks for block_id in b["block_ids"])
        ):
            kinds.append("modified")
            topics["modified"].append({"id": node_id, "number": b["number"], "title": b["title"]})
        if not kinds:
            if a["number"] != b["number"]:
                kinds.append("renumbered")
                topics["renumbered"].append({"id": node_id, "from": a["number"], "to": b["number"], "title": b["title"]})
            else:
                kinds.append("unchanged")
        rows_b.append({"node_id": node_id, "kinds": kinds, "a": _side(a), "b": _side(b)})

    # Removed topics go right after the nearest earlier A-topic that still exists in B.
    removed_after: dict[str | None, list[dict]] = {}
    anchor = None
    for node_id, a in topics_a.items():
        if node_id in topics_b:
            anchor = node_id
            continue
        topics["removed"].append({"id": node_id, "number": a["number"], "title": a["title"]})
        removed_after.setdefault(anchor, []).append({"node_id": node_id, "kinds": ["removed"], "a": _side(a), "b": None})

    rows = list(removed_after.get(None, []))
    for row in rows_b:
        rows.append(row)
        rows.extend(removed_after.get(row["node_id"], []))

    moves, moves_checked = possible_moves(
        [topics_a[item["id"]] for item in topics["removed"]], blocks_a,
        [topics_b[item["id"]] for item in topics["added"]], blocks_b,
    )

    return {
        "from": _revision_info(rev_a),
        "to": _revision_info(rev_b),
        "topics": topics,
        "blocks": blocks,
        "label_only": label_only,
        "rows": rows,
        "changed": sum(1 for row in rows if row["kinds"][0] not in ("unchanged", "renumbered")),
        "possible_moves": moves,
        "possible_moves_checked": moves_checked,
    }


def get_comparison(rev_a: Revision, rev_b: Revision) -> dict:
    """The full internal result (snake_case, with rows), cached until either revision's
    content_version or the engine changes."""
    cached = Comparison.objects.filter(from_revision=rev_a, to_revision=rev_b).first()
    if (
        cached
        and cached.engine_version == ENGINE_VERSION
        and cached.from_version == rev_a.content_version
        and cached.to_version == rev_b.content_version
    ):
        # A revision's name is its effective date, which publishing may set after the cache was
        # filled; content is what is cached, the names are always current.
        return {**cached.result, "from": _revision_info(rev_a), "to": _revision_info(rev_b)}
    result = compare(rev_a, rev_b)
    Comparison.objects.update_or_create(
        from_revision=rev_a,
        to_revision=rev_b,
        defaults={
            "from_version": rev_a.content_version,
            "to_version": rev_b.content_version,
            "engine_version": ENGINE_VERSION,
            "result": result,
            "computed_at": timezone.now(),
        },
    )
    return result


def changes_record(rev_a: Revision, rev_b: Revision) -> dict:
    """The `changes.json` object of docs/shared-content-format.md (camelCase, no rows), for pilot
    apps and for WS4's release package. Built from get_comparison(), so it shares its cache."""
    result = get_comparison(rev_a, rev_b)
    topics, blocks = result["topics"], result["blocks"]
    return {
        "format": "udl-release/1",
        "docId": rev_b.document.doc_id,
        "fromRevision": rev_a.number,
        "toRevision": rev_b.number,
        "topics": {kind: topics[kind] for kind in ("added", "removed", "moved", "modified", "renumbered")},
        "blocks": {kind: blocks[kind] for kind in ("added", "removed", "modified")},
        "labelOnly": result["label_only"],
    }


def _topic_blocks(rev: Revision, node_id: str) -> dict:
    return {
        b["block_id"]: b
        for b in Block.objects.filter(revision=rev, topic__node_id=node_id)
        .order_by("position")
        .values("block_id", "kind", "content", "text", "canon_hash")
    }


def topic_detail(rev_a: Revision, rev_b: Revision, node_id: str) -> dict | None:
    """Block-level detail for one topic row, or None when neither revision has the topic.
    Blocks follow B's order; a removed block follows the block that preceded it in A."""
    row = next((r for r in get_comparison(rev_a, rev_b)["rows"] if r["node_id"] == node_id), None)
    if row is None:
        return None
    blocks_a, blocks_b = _topic_blocks(rev_a, node_id), _topic_blocks(rev_b, node_id)

    def side(b: dict | None) -> dict | None:
        return {"text": b["text"], "content": b["content"]} if b else None

    removed_after: dict[str | None, list[dict]] = {}
    anchor = None
    for block_id, a in blocks_a.items():
        if block_id in blocks_b:
            anchor = block_id
        else:
            removed_after.setdefault(anchor, []).append(
                {"block_id": block_id, "kind": a["kind"], "change": "removed", "a": side(a), "b": None}
            )

    out = list(removed_after.get(None, []))
    for block_id, b in blocks_b.items():
        a = blocks_a.get(block_id)
        entry = {"block_id": block_id, "kind": b["kind"], "a": side(a), "b": side(b)}
        if a is None:
            entry["change"] = "added"
        elif a["canon_hash"] != b["canon_hash"]:
            entry["change"] = "modified"
            if a["kind"] == b["kind"]:
                entry["diff"] = block_diff(b["kind"], side(a), side(b))
            else:
                entry["diff"] = [{"op": "del", "text": a["text"]}, {"op": "ins", "text": b["text"]}]
        else:
            entry["change"] = "unchanged"
        out.append(entry)
        out.extend(removed_after.get(block_id, []))

    return {"topic": {"a": row["a"], "b": row["b"], "kinds": row["kinds"]}, "blocks": out}
