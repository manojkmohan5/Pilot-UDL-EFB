"""The answer-key check: the compare engine's result against a client revision key, in the
seven categories the keys carry (topics added, removed, moved, modified; blocks added,
removed, modified). Keys live in settings.SAMPLE_DATA_DIR/revision-keys/."""
from __future__ import annotations

import json
from pathlib import Path

from django.conf import settings

CATEGORIES = [
    ("Topics added", "topics", "added"),
    ("Topics removed", "topics", "removed"),
    ("Topics moved", "topics", "moved"),
    ("Topics modified", "topics", "modified"),
    ("Blocks added", "blocks", "added"),
    ("Blocks removed", "blocks", "removed"),
    ("Blocks modified", "blocks", "modified"),
]


def _ids(items) -> set[str]:
    return {item["id"] if isinstance(item, dict) else item for item in items}


def check_keys(result: dict, key: dict) -> list[dict]:
    """One row per category: counts on both sides, ok, and the ids only one side has."""
    rows = []
    for name, group, kind in CATEGORIES:
        ours, theirs = _ids(result[group][kind]), _ids(key[group][kind])
        rows.append({
            "name": name,
            "ours": len(ours),
            "theirs": len(theirs),
            "ok": ours == theirs,
            "only_ours": sorted(ours - theirs),
            "only_theirs": sorted(theirs - ours),
        })
    return rows


def key_path(doc_id: str, from_number: int, to_number: int) -> Path:
    return Path(settings.SAMPLE_DATA_DIR) / "revision-keys" / f"{doc_id}_Rev{from_number}_to_Rev{to_number}.json"


def load_key(doc_id: str, from_number: int, to_number: int) -> dict | None:
    """The client's key for this pair, or None when there is none."""
    path = key_path(doc_id, from_number, to_number)
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))
