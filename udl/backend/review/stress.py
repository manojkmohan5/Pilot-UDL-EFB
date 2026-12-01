"""A stress-test revision: a copy of a manual with several hundred known changes, and the answer
key that says exactly what the compare engine must report for it.

The airline's reviewers see revisions with several hundred changes (midpoint feedback); the client's
sample revisions change at most 46 topics. `build()` starts from a real revision and makes, with a
fixed seed so every run is the same:

- modified topics: one text block in each gets a sentence added
- moved topics: taken out of their section and put into a section of another chapter (some of them
  also edited, so "moved and edited" is covered)
- removed topics, and added topics with new text
- hidden moves: a topic removed and its text re-created under a new id in another chapter, which
  the engine counts as removed + added and lists in `possible_moves`
- every section is renumbered, as a real revision would be, and cross-reference labels are updated
  to the new numbers (label-only changes, which are not counted)

Topics that a cross-reference points to are never removed or moved, so the file stays valid.
"""
from __future__ import annotations

import copy
import random
from dataclasses import dataclass, field
from datetime import date, timedelta

from lxml import etree

from core import fltpub

NS = fltpub.NS
# The same hardened settings as core.fltpub: no entities, no network, no DTD.
_PARSER = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, remove_comments=True, remove_pis=True)
WORDS = (
    "altitude", "bleed", "cabin", "crossfeed", "deice", "elevator", "flap", "galley", "hydraulic", "ignition",
    "jettison", "lavatory", "manifold", "nacelle", "oxygen", "pitot", "quadrant", "rudder", "spoiler", "trim",
    "valve", "windshield", "yaw", "beacon", "circuit", "detector", "exhaust", "filter", "generator", "heater",
    "indicator", "junction", "knob", "lever", "monitor", "nozzle", "outlet", "pump", "relay", "sensor",
)


def _q(tag: str) -> str:
    return f"{{{NS}}}{tag}"


def _local(el) -> str:
    return etree.QName(el).localname


@dataclass
class Plan:
    modified: int = 300
    added: int = 40
    removed: int = 30
    moved: int = 40
    moved_edited: int = 10
    hidden: int = 3
    seed: int = 7


@dataclass
class Result:
    xml: bytes
    key: dict
    counts: dict = field(default_factory=dict)


def _touch(block, note: str) -> bool:
    """Add `note` to the block's last piece of text that is not a cross-reference label."""
    target = None
    for el in block.iter():
        if _local(el) == "xref":
            continue
        if el.text and el.text.strip():
            target = el
    if target is None:
        return False
    target.text = target.text.rstrip() + note
    return True


def build(source: bytes, plan: Plan | None = None) -> Result:
    plan = plan or Plan()
    rng = random.Random(plan.seed)
    root = etree.fromstring(source, _PARSER)
    meta = root.find(_q("meta"))
    doc_id = meta.find(_q("docId")).text
    from_number = int(meta.find(_q("revision")).text)
    effective = date.fromisoformat(meta.find(_q("effectiveDate")).text) + timedelta(days=90)
    meta.find(_q("revision")).text = str(from_number + 1)
    meta.find(_q("effectiveDate")).text = effective.isoformat()
    meta.find(_q("revisionDate")).text = (effective - timedelta(days=14)).isoformat()

    sections = [s for ch in root.findall(_q("chapter")) for s in ch.findall(_q("section"))]
    chapter_of = {s: s.getparent() for s in sections}
    topics = [t for s in sections for t in s.findall(_q("topic"))]
    old_number = {t.get("id"): t.get("number") for t in topics}
    title_of = {t.get("id"): t.findtext(_q("title")) for t in topics}
    targets = {x.get("target") for x in root.iter(_q("xref"))}
    used_ids = {el.get("id") for el in root.iter() if el.get("id")}

    def blocks(topic) -> list:
        return [b for b in topic if _local(b) != "title"]

    def new_id(prefix: str) -> str:
        n = 900000 if prefix == "p" else 9000
        while f"fm100-{prefix}{n}" in used_ids:
            n += 1
        used_ids.add(f"fm100-{prefix}{n}")
        return f"fm100-{prefix}{n}"

    def other_section(topic_section):
        choices = [s for s in sections if chapter_of[s] is not chapter_of[topic_section]]
        return rng.choice(choices)

    movable = [t for t in topics if t.get("id") not in targets]
    rng.shuffle(movable)
    removed = movable[: plan.removed]
    moved = movable[plan.removed: plan.removed + plan.moved]
    hidden = movable[plan.removed + plan.moved: plan.removed + plan.moved + plan.hidden]
    untouched = set(removed) | set(moved) | set(hidden)

    key = {
        "docId": doc_id, "fromRevision": from_number, "toRevision": from_number + 1,
        "topics": {"added": [], "removed": [], "moved": [], "modified": []},
        "blocks": {"added": [], "removed": [], "modified": []},
    }

    # Modified: a sentence added to one text block of each.
    candidates = [t for t in topics if t not in untouched]
    rng.shuffle(candidates)
    to_edit = moved[: plan.moved_edited] + candidates
    edited = []
    for topic in to_edit:
        if len(edited) >= plan.modified + min(plan.moved_edited, len(moved)):
            break
        for block in blocks(topic):
            if _touch(block, f" Stress-test change {len(edited) + 1}."):
                edited.append(topic)
                key["blocks"]["modified"].append(block.get("id"))
                break

    # Removed.
    for topic in removed:
        key["blocks"]["removed"] += [b.get("id") for b in blocks(topic)]
        topic.getparent().remove(topic)

    # Hidden moves: removed here, the same text under new ids in another chapter.
    hidden_pairs = []
    for topic in hidden:
        section = topic.getparent()
        twin = copy.deepcopy(topic)
        for el in twin.iter():
            if el.get("id"):
                el.set("id", new_id("t" if el is twin else "p"))
        for block in blocks(twin):
            if _touch(block, " Moved here."):
                break
        key["blocks"]["removed"] += [b.get("id") for b in blocks(topic)]
        key["blocks"]["added"] += [b.get("id") for b in blocks(twin)]
        target = other_section(section)
        section.remove(topic)
        existing = target.findall(_q("topic"))
        target.insert(list(target).index(existing[-1]) + 1 if existing else len(target), twin)
        hidden_pairs.append((topic.get("id"), twin.get("id")))

    # Moved: to the end of a section in another chapter.
    for topic in moved:
        section = topic.getparent()
        target = other_section(section)
        section.remove(topic)
        target.append(topic)

    # Added: new topics with new text, at random places.
    new_topics = []
    for i in range(plan.added):
        topic = etree.Element(_q("topic"), id=new_id("t"), number="00.00.0")
        title = etree.SubElement(topic, _q("title"))
        title.text = f"Stress Topic {i + 1}: {rng.choice(WORDS).capitalize()} {rng.choice(WORDS)}"
        para = etree.SubElement(topic, _q("para"), id=new_id("p"))
        para.text = " ".join(rng.choice(WORDS) for _ in range(36)).capitalize() + "."
        section = rng.choice(sections)
        existing = section.findall(_q("topic"))
        at = list(section).index(rng.choice(existing)) if existing else len(section)
        section.insert(at, topic)
        new_topics.append(topic)
        key["blocks"]["added"].append(para.get("id"))

    # Renumber every section, and show each cross-reference's target with its new number.
    number_of, live_title = {}, {}
    for section in sections:
        for i, topic in enumerate(section.findall(_q("topic")), 1):
            topic.set("number", f"{section.get('number')}.{i}")
            number_of[topic.get("id")] = topic.get("number")
            live_title[topic.get("id")] = topic.findtext(_q("title"))
    for xref in root.iter(_q("xref")):
        target = xref.get("target")
        if target in number_of:
            for child in list(xref):
                xref.remove(child)
            xref.text = f"{number_of[target]} {live_title[target]}"

    def ref(topic_id: str, number: str) -> dict:
        return {"id": topic_id, "number": number, "title": live_title.get(topic_id) or title_of.get(topic_id)}

    for topic in new_topics:
        key["topics"]["added"].append(ref(topic.get("id"), number_of[topic.get("id")]))
    for old_id, twin_id in hidden_pairs:
        key["topics"]["added"].append(ref(twin_id, number_of[twin_id]))
        key["topics"]["removed"].append(ref(old_id, old_number[old_id]))
    for topic in removed:
        key["topics"]["removed"].append(ref(topic.get("id"), old_number[topic.get("id")]))
    for topic in moved:
        tid = topic.get("id")
        key["topics"]["moved"].append({"id": tid, "from": old_number[tid], "to": number_of[tid], "title": live_title[tid]})
    for topic in edited:
        key["topics"]["modified"].append(ref(topic.get("id"), number_of[topic.get("id")]))

    changed = {item["id"] for group in ("added", "removed", "moved", "modified") for item in key["topics"][group]}
    meta.find(_q("changeSummary")).text = f"Stress test, generated with seed {plan.seed}: {len(changed)} topics changed."
    key["hiddenMoves"] = [{"removed": a, "added": b} for a, b in hidden_pairs]
    counts = {group: len(key["topics"][group]) for group in ("added", "removed", "moved", "modified")}
    counts["changed"] = len(changed)
    xml = etree.tostring(root, xml_declaration=True, encoding="UTF-8")
    return Result(xml=xml, key=key, counts=counts)
