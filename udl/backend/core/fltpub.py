"""Reader for the client's manual XML (namespace urn:sample:fltpub:1.0).

Rules, confirmed against the client's revision keys:
- every chapter, section, topic, block and checklist item carries a permanent id
- a cross-reference counts by its target id; its label is display text only, so a label
  that just shows the target's new number is not a content change
- lists, tables, checklists and MEL items are compared as structures
- an optional `compliance` attribute (tags separated by spaces) on a chapter, section, topic or
  block applies to everything inside it. Tags are not content: they never change a canon hash

Block `content` shapes (stored as JSON on core.models.Block):
  para/note/caution/warning  {"segments": [{"text": "..."} | {"xref": "<target id>", "label": "..."}]}
  list                       {"items": ["..."]}
  table                      {"rows": [{"header": bool, "cells": ["..."]}]}
  checklist                  {"checks": [{"id": "...", "challenge": "...", "response": "..."}]}
  melItem                    {"category": "A-D", "installed": "n", "required": "n", "remarks": "..."}
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from lxml import etree

NS = "urn:sample:fltpub:1.0"
META_FIELDS = (
    "docId", "title", "docType", "applicability", "revision", "revisionDate",
    "effectiveDate", "owner", "changeSummary", "classification",
)
DOC_TYPES = ("FM", "FOM", "WOM", "MEL")
BLOCK_KINDS = frozenset({"para", "note", "caution", "warning", "list", "table", "checklist", "melItem"})
TEXT_KINDS = frozenset({"para", "note", "caution", "warning"})
ID_RE = re.compile(r"^([a-z0-9]+-[cstp][0-9]+|[A-Z0-9-]+)$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
MAX_ERRORS = 40
COMPLIANCE_TAG_RE = re.compile(r"^[\w.:-]+$")  # an XML NMTOKEN: letters, digits, . - _ :
COMPLIANCE_TAG_MAX_LENGTH = 60  # what core.models stores per tag
COMPLIANCE_TAGS_MAX = 20  # tags on one element
SCHEMA_PATH = Path(__file__).resolve().parent / "schema" / "sample-fltpub.xsd"

# Hardened parser: no entity expansion, no network, no DTD loading.
_PARSER = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, remove_comments=True, remove_pis=True)


def norm(s: str | None) -> str:
    return " ".join((s or "").split())


def _j(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def canon_hash(canon: str) -> str:
    return hashlib.sha1(canon.encode("utf-8")).hexdigest()


@dataclass
class NodeData:
    id: str
    kind: str  # chapter | section | topic
    parent: str | None
    number: str
    title: str
    children: list[str] = field(default_factory=list)  # node ids, or block ids for a topic
    compliance: list[str] = field(default_factory=list)  # tags written on this element


@dataclass
class BlockData:
    id: str
    kind: str
    topic: str
    content: dict
    text: str
    canon: str
    compliance: list[str] = field(default_factory=list)  # tags written on this block

    @property
    def canon_hash(self) -> str:
        return canon_hash(self.canon)


@dataclass
class Parsed:
    ok: bool
    errors: list[str]
    error_count: int
    meta: dict
    nodes: list[NodeData]
    blocks: dict[str, BlockData]
    counts: dict
    xrefs: list[tuple[str, str]]  # (from block id, target id)
    check_ids: dict[str, str]  # checklist item id -> checklist block id

    @property
    def topics(self) -> list[NodeData]:
        return [n for n in self.nodes if n.kind == "topic"]

    @property
    def compliance(self) -> list[str]:
        """Every compliance tag used in the file, sorted."""
        return sorted({tag for n in self.nodes for tag in n.compliance} | {tag for b in self.blocks.values() for tag in b.compliance})


def _fail(message: str) -> Parsed:
    return Parsed(False, [message], 1, {}, [], {}, {}, [], {})


def _local(el) -> str:
    return etree.QName(el).localname


def _kids(el, name: str | None = None):
    return [
        c for c in el
        if isinstance(c.tag, str) and etree.QName(c).namespace == NS and (name is None or _local(c) == name)
    ]


def _text_of(el, name: str) -> str:
    k = _kids(el, name)
    return norm("".join(k[0].itertext())) if k else ""


def parse(data: bytes | str) -> Parsed:
    """Read a manual. Never raises on bad input; the result carries plain-language errors
    that say what is wrong and how to fix it."""
    if isinstance(data, str):
        data = data.encode("utf-8")
    if not data or not data.strip():
        return _fail("The file is empty. Export the manual again and upload the new file.")
    try:
        root = etree.fromstring(data, _PARSER)
    except etree.XMLSyntaxError as e:
        return _fail(f"The file is not well-formed XML ({norm(str(e))[:160]}). Fix the markup and upload it again.")
    q = etree.QName(root)
    if q.localname != "manual":
        return _fail(f"The root element is <{q.localname}>. A manual file starts with <manual>.")
    if q.namespace != NS:
        return _fail(f'The elements are not in the {NS} namespace. Add xmlns="{NS}" to the <manual> element.')
    entity = next(root.iter(etree.Entity), None)  # left unexpanded by _PARSER, so its text would be lost
    if entity is not None:
        return _fail(
            f"The file uses the XML entity {entity.text} (line {entity.sourceline}). Replace it with its text and upload it again."
        )

    errors: list[str] = []
    meta_el = _kids(root, "meta")
    if not meta_el:
        return _fail("The file has no <meta> block. Add <meta> with the document ID, title, type, revision and dates.")
    meta: dict[str, str] = {}
    for f in META_FIELDS:
        k = _kids(meta_el[0], f)
        meta[f] = norm("".join(k[0].itertext())) if k else ""
        if not k or (not meta[f] and f != "changeSummary"):
            errors.append(f"<meta> is missing <{f}>. Add it so United Document Library can file the revision.")
    if meta["docType"] and meta["docType"] not in DOC_TYPES:
        errors.append(f'<docType> is "{meta["docType"]}". Use FM, FOM, WOM or MEL.')
    if meta["revision"] and not meta["revision"].isdigit():
        errors.append(f'<revision> is "{meta["revision"]}". Use a whole number such as 3.')
    for f in ("revisionDate", "effectiveDate"):
        if meta[f] and not DATE_RE.match(meta[f]):
            errors.append(f'<{f}> is "{meta[f]}". Use a date in the form 2026-12-01.')

    nodes: list[NodeData] = []
    by_id: dict[str, NodeData] = {}
    blocks: dict[str, BlockData] = {}
    xrefs: list[tuple[str, str]] = []
    check_ids: dict[str, str] = {}
    seen: set[str] = set()

    def take(id_: str | None, what: str) -> bool:
        if not id_:
            errors.append(f"{what} has no id. Every chapter, section, topic and block needs a permanent id.")
            return False
        if id_ in seen:
            errors.append(f"Node ID {id_} is used more than once. Give each element its own id.")
            return False
        seen.add(id_)
        if not ID_RE.match(id_):
            errors.append(f"{id_} is not a valid node ID. Use the form fm100-t0001.")
        return True

    def tags_of(el, what: str) -> list[str]:
        """The element's compliance tags as written, in order, each once."""
        raw = el.get("compliance")
        if raw is None:
            return []
        tags = list(dict.fromkeys(raw.split()))
        for tag in tags:
            if len(tag) > COMPLIANCE_TAG_MAX_LENGTH:
                errors.append(
                    f"{what} has a compliance tag of {len(tag)} characters. Use tags of at most {COMPLIANCE_TAG_MAX_LENGTH} characters."
                )
            elif not COMPLIANCE_TAG_RE.match(tag):
                errors.append(
                    f'{what} has the compliance tag "{tag}". Use letters, digits, ".", "-", "_" and ":" in a tag, and separate tags with spaces.'
                )
        if len(tags) > COMPLIANCE_TAGS_MAX:
            errors.append(f"{what} has {len(tags)} compliance tags. Use at most {COMPLIANCE_TAGS_MAX} on one element.")
        return tags

    def read_block(b, topic_id: str) -> str | None:
        kind, id_ = _local(b), b.get("id")
        if kind not in BLOCK_KINDS:
            errors.append(f"Topic {topic_id} contains <{kind}>, which the schema does not allow.")
            return None
        if not take(id_, f"A <{kind}> in topic {topic_id}"):
            return None
        if kind in TEXT_KINDS:
            segs: list[dict] = []
            if b.text:
                segs.append({"text": b.text})
            for c in b:
                if isinstance(c.tag, str) and _local(c) == "xref":
                    target = c.get("target") or ""
                    segs.append({"xref": target, "label": norm("".join(c.itertext()))})
                    xrefs.append((id_, target))
                if c.tail:
                    segs.append({"text": c.tail})
            text = norm("".join(s["text"] if "text" in s else s["label"] for s in segs))
            canon = kind + "|" + norm("".join(s["text"] if "text" in s else f"[[{s['xref']}]]" for s in segs))
            content = {"segments": segs}
        elif kind == "list":
            items = [norm("".join(i.itertext())) for i in _kids(b, "item")]
            text, canon, content = "\n".join(items), "list|" + _j(items), {"items": items}
        elif kind == "table":
            rows = [
                {"header": r.get("header") == "true", "cells": [norm("".join(c.itertext())) for c in _kids(r, "cell")]}
                for r in _kids(b, "row")
            ]
            text = "\n".join(" | ".join(r["cells"]) for r in rows)
            canon, content = "table|" + _j(rows), {"rows": rows}
        elif kind == "checklist":
            checks = [
                {"id": c.get("id") or "", "challenge": _text_of(c, "challenge"), "response": _text_of(c, "response")}
                for c in _kids(b, "check")
            ]
            for c in checks:
                if take(c["id"], f"A checklist item in {id_}"):
                    check_ids[c["id"]] = id_
            text = "\n".join(f"{c['challenge']} — {c['response']}" for c in checks)
            canon, content = "checklist|" + _j(checks), {"checks": checks}
        else:  # melItem
            mel = {
                "category": b.get("category") or "", "installed": b.get("installed") or "",
                "required": b.get("required") or "", "remarks": _text_of(b, "remarks"),
            }
            text = f"Category {mel['category']}. Installed {mel['installed']}, required {mel['required']}. {mel['remarks']}"
            canon, content = "mel|" + _j(mel), mel
        blocks[id_] = BlockData(id_, kind, topic_id, content, text, canon, tags_of(b, f"Block {id_}"))
        return id_

    levels = (("chapter", "section"), ("section", "topic"), ("topic", None))

    def walk(el, level: int, parent: str | None) -> None:
        name, child_name = levels[level]
        for e in _kids(el, name):
            id_, number, title = e.get("id"), e.get("number") or "", _text_of(e, "title")
            label = f"A {name}" + (f' ("{title[:60]}")' if title else "") + (f" in {parent}" if parent else "")
            if not take(id_, label):
                continue
            if not number:
                errors.append(f"{name.capitalize()} {id_} has no number attribute. Add one, for example 03.50.5.")
            if not title:
                errors.append(f"{name.capitalize()} {id_} has no <title>. Add one.")
            node = NodeData(id_, name, parent, number, title, compliance=tags_of(e, f"{name.capitalize()} {id_}"))
            nodes.append(node)
            by_id[id_] = node
            if parent:
                by_id[parent].children.append(id_)
            if child_name:
                walk(e, level + 1, id_)
            else:
                for b in _kids(e):
                    if _local(b) != "title":
                        bid = read_block(b, id_)
                        if bid:
                            node.children.append(bid)

    walk(root, 0, None)
    if not any(n.kind == "topic" for n in nodes):
        errors.append("No topics were found. A manual needs chapter, section and topic elements.")
    known = set(by_id) | set(blocks) | set(check_ids)
    for src, target in [x for x in xrefs if x[1] not in known][:5]:
        errors.append(
            f"The cross-reference in {src} points to {target}, which is not in this file. Fix the target or remove the link."
        )
    counts = {
        "chapters": sum(n.kind == "chapter" for n in nodes),
        "sections": sum(n.kind == "section" for n in nodes),
        "topics": sum(n.kind == "topic" for n in nodes),
        "blocks": len(blocks),
        "xrefs": len(xrefs),
    }
    return Parsed(not errors, errors[:MAX_ERRORS], len(errors), meta, nodes, blocks, counts, xrefs, check_ids)


_schema: etree.XMLSchema | None = None


def schema() -> etree.XMLSchema:
    global _schema
    if _schema is None:
        _schema = etree.XMLSchema(etree.parse(str(SCHEMA_PATH)))
    return _schema


SCHEMA_FIX = "Correct it so the file matches the manual schema (sample-fltpub.xsd), then upload it again."


def _plain(message: str) -> str:
    """The validator's message without the namespace in every element name."""
    return re.sub(r"\{[^}]*\}", "", message).strip()


def schema_errors(data: bytes | str, limit: int = 20) -> list[str]:
    """Validate against sample-fltpub.xsd. Empty list means valid."""
    if isinstance(data, str):
        data = data.encode("utf-8")
    try:
        doc = etree.fromstring(data, _PARSER)
    except etree.XMLSyntaxError as e:
        return [norm(str(e))]
    s = schema()
    if s.validate(doc):
        return []
    return [f"Line {e.line}: {_plain(e.message)} {SCHEMA_FIX}" for e in list(s.error_log)[:limit]]
