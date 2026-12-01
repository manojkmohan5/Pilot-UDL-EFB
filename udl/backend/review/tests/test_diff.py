"""T3: the block-level diff algorithms."""
from review.diff import (
    ROW_CAP,
    WORD_CAP,
    block_diff,
    checks_diff,
    mel_diff,
    rows_diff,
    word_diff,
)


def joined(diff, keep):
    return "".join(piece["text"] for piece in diff if piece["op"] in keep)


def test_word_diff_marks_the_changed_word_and_rebuilds_both_texts():
    a, b = "The crew should check the fuel.", "The crew must check the fuel."
    diff = word_diff(a, b)
    assert {"op": "del", "text": "should "} in diff and {"op": "ins", "text": "must "} in diff
    assert joined(diff, {"eq", "del"}) == a
    assert joined(diff, {"eq", "ins"}) == b


def test_word_diff_keeps_the_space_before_a_removed_or_added_tail():
    # fm100-p06318, FM-S100 15 JUL 2026 to Rev 3: the last sentence is removed.
    a, b = "Report it to the Sample Operations Center. See 01.30.5 Abbreviation Group 5.", "Report it to the Sample Operations Center."
    diff = word_diff(a, b)
    assert joined(diff, {"eq", "del"}) == a and joined(diff, {"eq", "ins"}) == b
    assert diff[-1] == {"op": "del", "text": " See 01.30.5 Abbreviation Group 5."}
    diff = word_diff(b, a)
    assert joined(diff, {"eq", "del"}) == b and joined(diff, {"eq", "ins"}) == a
    assert diff[-1] == {"op": "ins", "text": " See 01.30.5 Abbreviation Group 5."}


def test_word_diff_identical_text_is_one_eq():
    assert word_diff("Set the brakes.", "Set the brakes.") == [{"op": "eq", "text": "Set the brakes."}]


def test_word_diff_caps_long_text_at_one_del_and_one_ins():
    long_a, long_b = "word " * (WORD_CAP + 1), "other " * 3
    assert word_diff(long_a, long_b) == [{"op": "del", "text": long_a}, {"op": "ins", "text": long_b}]


def test_list_rows_align_and_modified_items_get_a_word_diff():
    diff = rows_diff(["Alpha one", "Bravo two", "Charlie"], ["Alpha one", "Bravo three", "Charlie", "Delta"])
    assert [row["op"] for row in diff] == ["eq", "mod", "eq", "ins"]
    assert {"op": "ins", "text": "three"} in diff[1]["diff"]


def test_rows_beyond_the_cap_are_shown_as_removed_and_added():
    a, b = [f"Item {n}" for n in range(ROW_CAP + 1)], ["Item 0"]
    assert {row["op"] for row in rows_diff(a, b)} == {"del", "ins"}


def test_table_rows_get_a_diff_per_cell():
    a = [{"header": True, "cells": ["Item", "Limit"]}, {"header": False, "cells": ["Flaps 5", "250 kt"]}]
    b = [{"header": True, "cells": ["Item", "Limit"]}, {"header": False, "cells": ["Flaps 5", "230 kt"]}]
    diff = rows_diff(a, b)
    assert [row["op"] for row in diff] == ["eq", "mod"]
    assert diff[1]["diff"][0] == [{"op": "eq", "text": "Flaps 5"}]
    assert {"op": "del", "text": "250 "} in diff[1]["diff"][1]


def test_checks_align_by_id_and_removed_check_follows_its_predecessor():
    a = [{"id": "c1", "challenge": "Brakes", "response": "SET"}, {"id": "c2", "challenge": "Lights", "response": "ON"},
         {"id": "c3", "challenge": "Doors", "response": "CLOSED"}]
    b = [{"id": "c1", "challenge": "Brakes", "response": "RELEASED"}, {"id": "c3", "challenge": "Doors", "response": "CLOSED"},
         {"id": "c4", "challenge": "Seats", "response": "UPRIGHT"}]
    diff = checks_diff(a, b)
    assert [(row["op"], (row["b"] or row["a"])["id"]) for row in diff] == [("mod", "c1"), ("del", "c2"), ("eq", "c3"), ("ins", "c4")]
    assert {"op": "ins", "text": "RELEASED"} in diff[0]["diff"]["response"]


def test_mel_item_lists_changed_fields_only():
    a = {"category": "C", "installed": "2", "required": "1", "remarks": "May be inoperative."}
    b = {"category": "B", "installed": "2", "required": "1", "remarks": "May be inoperative."}
    assert mel_diff(a, b) == [{"field": "category", "a": "C", "b": "B"}]
    assert block_diff("melItem", {"text": "", "content": a}, {"text": "", "content": b}) == mel_diff(a, b)
