"""Block-level differences for the topic detail view.

Text kinds (para, note, caution, warning) get a word-level LCS diff:
    [{"op": "eq" | "del" | "ins", "text": "..."}]
Words are split on whitespace and each keeps its trailing spacing, so joining the `eq` and
`ins` texts gives B's text and joining `eq` and `del` gives A's, also when one text ends
before the other. When either side has more than WORD_CAP words the diff is one `del` and
one `ins`.

Lists and tables align their rows with an LCS on the row text, checklists align checks by id:
    [{"op": "eq" | "del" | "ins" | "mod", "a": <row> | None, "b": <row> | None, "diff": ...}]
`diff` is present on `mod` rows only: a word diff for a list item, a list of word diffs (one
per cell) for a table row, {"challenge": ..., "response": ...} word diffs for a check.

MEL items: a list of changed fields, [{"field": "category", "a": "C", "b": "B"}].
"""
from __future__ import annotations

import re

WORD_CAP = 1500
ROW_CAP = 1500  # lists and tables longer than this are shown as wholly removed and added
_TOKEN = re.compile(r"\S+\s*")


def _lcs_ops(a: list, b: list) -> list[tuple[str, int | None, int | None]]:
    """Edit script ('eq', i, j) / ('del', i, None) / ('ins', None, j) from an LCS of a and b."""
    start = 0
    while start < len(a) and start < len(b) and a[start] == b[start]:
        start += 1
    end_a, end_b = len(a), len(b)
    while end_a > start and end_b > start and a[end_a - 1] == b[end_b - 1]:
        end_a, end_b = end_a - 1, end_b - 1
    mid_a, mid_b = a[start:end_a], b[start:end_b]

    n, m = len(mid_a), len(mid_b)
    table = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n - 1, -1, -1):
        row, below = table[i], table[i + 1]
        for j in range(m - 1, -1, -1):
            row[j] = below[j + 1] + 1 if mid_a[i] == mid_b[j] else max(below[j], row[j + 1])

    ops = [("eq", k, k) for k in range(start)]
    i = j = 0
    while i < n and j < m:
        if mid_a[i] == mid_b[j]:
            ops.append(("eq", start + i, start + j))
            i, j = i + 1, j + 1
        elif table[i + 1][j] >= table[i][j + 1]:
            ops.append(("del", start + i, None))
            i += 1
        else:
            ops.append(("ins", None, start + j))
            j += 1
    ops += [("del", start + k, None) for k in range(i, n)]
    ops += [("ins", None, start + k) for k in range(j, m)]
    ops += [("eq", end_a + k, end_b + k) for k in range(len(a) - end_a)]
    return ops


def word_diff(a: str, b: str) -> list[dict]:
    """Word-level diff of two texts; adjacent pieces with the same op are merged."""
    a_tokens, b_tokens = _TOKEN.findall(a or ""), _TOKEN.findall(b or "")
    if len(a_tokens) > WORD_CAP or len(b_tokens) > WORD_CAP:
        return [piece for piece in ({"op": "del", "text": a}, {"op": "ins", "text": b}) if piece["text"]]
    a_words, b_words = [t.rstrip() for t in a_tokens], [t.rstrip() for t in b_tokens]
    lead_a, lead_b = a[: len(a) - len(a.lstrip())] if a else "", b[: len(b) - len(b.lstrip())] if b else ""

    out: list[dict] = []

    def add(op: str, text: str) -> None:
        if not text:
            return
        if out and out[-1]["op"] == op:
            out[-1]["text"] += text
        else:
            out.append({"op": op, "text": text})

    if lead_a == lead_b:
        add("eq", lead_b)
    else:
        add("del", lead_a)
        add("ins", lead_b)
    # A word both texts share has the same spacing after it, except where one text ends there and
    # the other goes on. That spacing belongs to the longer text only, so it opens that text's
    # next piece: "Center." then del " See 01.30.5.", never "Center.See".
    only_a = only_b = ""
    for op, i, j in _lcs_ops(a_words, b_words):
        if op == "eq":
            a_tok, b_tok = a_tokens[i], b_tokens[j]
            word = b_tok.rstrip()
            a_space, b_space = a_tok[len(word):], b_tok[len(word):]
            if a_space == b_space or (a_space and b_space):
                add("eq", b_tok)
            else:
                add("eq", word)
                only_a, only_b = a_space, b_space
        elif op == "del":
            add("del", only_a + a_tokens[i])
            only_a = ""
        else:
            add("ins", only_b + b_tokens[j])
            only_b = ""
    return out


def _pair_rows(ops: list[tuple[str, int | None, int | None]]) -> list[tuple[str, int | None, int | None]]:
    """Turn a run of deletions followed by insertions into `mod` pairs, position by position."""
    result: list[tuple[str, int | None, int | None]] = []
    k = 0
    while k < len(ops):
        if ops[k][0] == "eq":
            result.append(ops[k])
            k += 1
            continue
        dels, ins = [], []
        while k < len(ops) and ops[k][0] != "eq":
            (dels if ops[k][0] == "del" else ins).append(ops[k])
            k += 1
        for d, s in zip(dels, ins):
            result.append(("mod", d[1], s[2]))
        result += dels[len(ins):] + ins[len(dels):]
    return result


def _row_text(row) -> str:
    return " | ".join(row["cells"]) if isinstance(row, dict) else row


def rows_diff(a_rows: list, b_rows: list) -> list[dict]:
    """Align list items or table rows with an LCS on their text, then word-diff modified rows."""
    if len(a_rows) > ROW_CAP or len(b_rows) > ROW_CAP:
        return [{"op": "del", "a": r, "b": None} for r in a_rows] + [{"op": "ins", "a": None, "b": r} for r in b_rows]
    ops = _pair_rows(_lcs_ops([_row_text(r) for r in a_rows], [_row_text(r) for r in b_rows]))
    out = []
    for op, i, j in ops:
        a_row = a_rows[i] if i is not None else None
        b_row = b_rows[j] if j is not None else None
        entry = {"op": op, "a": a_row, "b": b_row}
        if op == "mod":
            if isinstance(b_row, dict):
                width = max(len(a_row["cells"]), len(b_row["cells"]))
                a_cells = a_row["cells"] + [""] * (width - len(a_row["cells"]))
                b_cells = b_row["cells"] + [""] * (width - len(b_row["cells"]))
                entry["diff"] = [word_diff(x, y) for x, y in zip(a_cells, b_cells)]
            else:
                entry["diff"] = word_diff(a_row, b_row)
        out.append(entry)
    return out


def checks_diff(a_checks: list[dict], b_checks: list[dict]) -> list[dict]:
    """Align checklist items by id. Removed checks follow the check that preceded them in A."""
    b_ids = {c["id"] for c in b_checks}
    a_by_id = {c["id"]: c for c in a_checks}
    removed_after: dict[str | None, list[dict]] = {}
    anchor = None
    for c in a_checks:
        if c["id"] in b_ids:
            anchor = c["id"]
        else:
            removed_after.setdefault(anchor, []).append({"op": "del", "a": c, "b": None})

    out = list(removed_after.get(None, []))
    for c in b_checks:
        old = a_by_id.get(c["id"])
        if old is None:
            out.append({"op": "ins", "a": None, "b": c})
        elif old == c:
            out.append({"op": "eq", "a": old, "b": c})
        else:
            out.append({
                "op": "mod", "a": old, "b": c,
                "diff": {f: word_diff(old.get(f, ""), c.get(f, "")) for f in ("challenge", "response")},
            })
        out.extend(removed_after.get(c["id"], []))
    return out


MEL_FIELDS = ("category", "installed", "required", "remarks")


def mel_diff(a: dict, b: dict) -> list[dict]:
    return [{"field": f, "a": a.get(f, ""), "b": b.get(f, "")} for f in MEL_FIELDS if a.get(f, "") != b.get(f, "")]


TEXT_KINDS = frozenset({"para", "note", "caution", "warning"})


def block_diff(kind: str, a: dict, b: dict) -> list[dict]:
    """The diff for one modified block, given A's and B's {"text", "content"}."""
    if kind in TEXT_KINDS:
        return word_diff(a["text"], b["text"])
    if kind == "list":
        return rows_diff(a["content"].get("items", []), b["content"].get("items", []))
    if kind == "table":
        return rows_diff(a["content"].get("rows", []), b["content"].get("rows", []))
    if kind == "checklist":
        return checks_diff(a["content"].get("checks", []), b["content"].get("checks", []))
    if kind == "melItem":
        return mel_diff(a["content"], b["content"])
    return word_diff(a["text"], b["text"])
