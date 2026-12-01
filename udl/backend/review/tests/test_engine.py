"""T1: the compare engine on the client's sample set."""
import time

import pytest

from core.models import Revision
from review.compare import ENGINE_VERSION, compare, get_comparison
from review.models import Comparison

pytestmark = pytest.mark.django_db


def rev(doc_id: str, number: int) -> Revision:
    return Revision.objects.select_related("document").get(document__doc_id=doc_id, number=number)


def ids(items):
    return {item["id"] for item in items}


def test_engine_fom_rev12_to_13_matches_team_test_expectation(sample_set):
    result = compare(rev("FOM", 12), rev("FOM", 13))
    assert ids(result["topics"]["added"]) == {"fom-t0901"}
    assert ids(result["topics"]["moved"]) == {"fom-t0005"}
    assert ids(result["topics"]["modified"]) == {"fom-t0025", "fom-t0073", "fom-t0121", "fom-t0170", "fom-t0217"}
    assert result["blocks"]["removed"] == ["fom-p01510"]
    assert result["from"]["label"] == "15 MAY 2026" and result["to"]["doc_id"] == "FOM"


def test_engine_rows_follow_b_order_with_kinds_as_words(sample_set):
    result = compare(rev("FOM", 12), rev("FOM", 13))
    by_id = {row["node_id"]: row for row in result["rows"]}
    assert by_id["fom-t0901"]["kinds"] == ["added"] and by_id["fom-t0901"]["a"] is None
    assert "moved" in by_id["fom-t0005"]["kinds"]
    assert by_id["fom-t0005"]["a"]["section"] != by_id["fom-t0005"]["b"]["section"]
    assert result["changed"] == 7


def test_engine_removed_topic_follows_its_nearest_earlier_survivor(sample_set):
    result = compare(rev("FM-S100", 2), rev("FM-S100", 3))
    order = [row["node_id"] for row in result["rows"]]
    removed = [row for row in result["rows"] if row["kinds"] == ["removed"]]
    assert {row["node_id"] for row in removed} == {"fm100-t0022", "fm100-t0368"}
    i = order.index("fm100-t0022")
    assert result["rows"][i]["b"] is None and order[i - 1] == "fm100-t0021"


def test_engine_label_only_change_is_not_a_modification(sample_set):
    result = compare(rev("FM-S100", 0), rev("FM-S100", 1))
    assert "fm100-p01197" not in result["blocks"]["modified"]
    assert result["label_only"] >= 1


def test_engine_caches_until_content_version_changes(sample_set):
    a, b = rev("FOM", 12), rev("FOM", 13)
    get_comparison(a, b)
    first = Comparison.objects.get(from_revision=a, to_revision=b).computed_at
    get_comparison(a, b)
    assert Comparison.objects.get(from_revision=a, to_revision=b).computed_at == first

    b.content_version += 1  # an SSI marking would bump it; not saved, so the sample set stays as loaded
    get_comparison(a, b)
    row = Comparison.objects.get(from_revision=a, to_revision=b)
    assert row.computed_at > first and row.to_version == b.content_version


def test_engine_recomputes_a_comparison_cached_by_an_older_engine(sample_set):
    a, b = rev("FOM", 12), rev("FOM", 13)
    get_comparison(a, b)
    Comparison.objects.filter(from_revision=a, to_revision=b).update(engine_version=ENGINE_VERSION - 1, result={"stale": True})
    assert "stale" not in get_comparison(a, b)
    assert Comparison.objects.get(from_revision=a, to_revision=b).engine_version == ENGINE_VERSION


def test_engine_fm_s100_rev2_to_3_under_five_seconds(sample_set):
    start = time.perf_counter()
    compare(rev("FM-S100", 2), rev("FM-S100", 3))
    assert time.perf_counter() - start < 5
