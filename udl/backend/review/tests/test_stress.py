"""The compare engine at the airline's size: a generated revision of FM-S100 with several hundred known
changes (review.stress), checked against its own answer key in the client's seven categories."""
from io import StringIO

import pytest
from django.core.management import call_command

from core import fltpub
from core.models import Revision
from ingest.intake import receive_xml
from review import compare as engine
from review.compare import compare
from review.keys import check_keys
from review.stress import Plan, build

pytestmark = pytest.mark.django_db


@pytest.fixture
def media(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    return tmp_path


@pytest.fixture(scope="module")
def stress(data_dir):
    return build((data_dir / "xml" / "FM-S100_Rev3.xml").read_bytes())


def test_the_stress_revision_is_a_valid_manual_with_hundreds_of_changes(stress):
    parsed = fltpub.parse(stress.xml)
    assert parsed.ok, parsed.errors
    assert fltpub.schema_errors(stress.xml) == []
    assert stress.counts == {"added": 43, "removed": 33, "moved": 40, "modified": 310, "changed": 416}
    assert stress.key["toRevision"] == 4 and parsed.meta["revision"] == "4"


def test_the_same_seed_makes_the_same_revision(data_dir, stress):
    again = build((data_dir / "xml" / "FM-S100_Rev3.xml").read_bytes(), Plan())
    assert again.xml == stress.xml and again.key == stress.key


def test_the_engine_matches_the_stress_key_in_every_category(sample_set, users, media, stress):
    draft = receive_xml(stress.xml, "FM-S100_Rev4_stress.xml", source=Revision.Source.UPLOAD,
                        author=users["priya.nair"], actor=users["priya.nair"])
    base = Revision.objects.get(document=draft.document, number=3)
    result = compare(base, draft)

    rows = check_keys(result, stress.key)
    assert all(row["ok"] for row in rows), [row for row in rows if not row["ok"]]
    assert result["changed"] == 416
    # The three topics re-created under new ids are flagged, and nothing else is.
    flagged = {(m["removed"], m["added"]) for m in result["possible_moves"]}
    assert flagged == {(m["removed"], m["added"]) for m in stress.key["hiddenMoves"]}
    assert all(m["similarity"] >= 0.8 for m in result["possible_moves"])
    # Moved topics name both chapters; ten of them were also edited.
    moved = [row for row in result["rows"] if "moved" in row["kinds"]]
    assert len(moved) == 40 and all(row["a"]["chapter"][:2] != row["b"]["chapter"][:2] for row in moved)
    assert sum("modified" in row["kinds"] for row in moved) == 10
    # Renumbering follows from the edits, and is reported apart from real changes.
    assert len(result["topics"]["renumbered"]) > 100


def test_the_command_writes_the_files_and_checks_the_engine(sample_set, users, media, tmp_path):
    out = StringIO()
    call_command("make_stress_revision", "--load", "--out", str(tmp_path / "stress"), "--as", "priya.nair", stdout=out)
    text = out.getvalue()
    assert "416 topics changed" in text
    assert text.count("Pass") == 7 and "Fail" not in text
    assert "Hidden moves     found 3 of 3, other pairs flagged 0" in text
    assert (tmp_path / "stress" / "FM-S100_Rev4_stress.xml").is_file()
    assert (tmp_path / "stress" / "FM-S100_Rev3_to_Rev4_stress_key.json").is_file()


def test_the_hidden_move_check_stops_at_its_time_budget_and_says_so(monkeypatch):
    """A large revision cannot hold the compare page up: past its time budget the check stops and says so."""
    def topic(node_id: str, block: str) -> dict:
        return {"node_id": node_id, "block_ids": [block], "number": "1.1", "title": node_id, "section": "1", "chapter": "1"}

    blocks = {"x": {"text": "the crew checks the doors before taxi"}, "y": {"text": "the crew checks the doors before taxi"}}
    removed, added = [topic("old-id", "x")], [topic("new-id", "y")]
    pairs, checked = engine.possible_moves(removed, blocks, added, blocks)
    assert [(p["removed"], p["added"]) for p in pairs] == [("old-id", "new-id")] and checked["complete"] is True
    monkeypatch.setattr(engine, "TIME_BUDGET", -1.0)  # the budget is spent before the first topic
    pairs, checked = engine.possible_moves(removed, blocks, added, blocks)
    assert pairs == [] and checked == {"removed": 1, "added": 1, "complete": False}
