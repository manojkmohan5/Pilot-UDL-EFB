"""T2: the acceptance test for the compare engine, against the client's revision keys."""
import pytest
from django.core.management import call_command

from core.models import Revision
from review.compare import get_comparison
from review.keys import check_keys, load_key

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("a,b", [(0, 1), (1, 2), (2, 3)])
def test_engine_matches_client_key(sample_set, a, b):
    rev_a, rev_b = (Revision.objects.get(document__doc_id="FM-S100", number=n) for n in (a, b))
    rows = check_keys(get_comparison(rev_a, rev_b), load_key("FM-S100", a, b))
    assert len(rows) == 7
    failing = [row for row in rows if not row["ok"]]
    assert not failing, failing


def test_check_keys_reports_the_ids_only_one_side_has():
    result = {"topics": {k: [] for k in ("added", "removed", "moved", "modified")},
              "blocks": {"added": ["p1", "p2"], "removed": [], "modified": []}}
    key = {"topics": {k: [] for k in ("added", "removed", "moved", "modified")},
           "blocks": {"added": ["p2", "p3"], "removed": [], "modified": []}}
    row = check_keys(result, key)[4]
    assert row == {"name": "Blocks added", "ours": 2, "theirs": 2, "ok": False, "only_ours": ["p1"], "only_theirs": ["p3"]}


def test_check_keys_command_prints_21_passing_rows(sample_set, capsys):
    call_command("check_keys")
    out = capsys.readouterr().out
    assert out.count("Pass") == 21 and "Fail" not in out


def test_key_check_endpoint_for_a_keyed_pair_and_an_unkeyed_one(sample_set, client_as):
    jordan = client_as("jordan.chen")
    a, b = (Revision.objects.get(document__doc_id="FM-S100", number=n) for n in (2, 3))
    body = jordan.get(f"/api/review/compare/{a.pk}/{b.pk}/key-check/").json()
    assert body["available"] is True and len(body["rows"]) == 7 and all(row["ok"] for row in body["rows"])

    fom12, fom13 = (Revision.objects.get(document__doc_id="FOM", number=n) for n in (12, 13))
    assert jordan.get(f"/api/review/compare/{fom12.pk}/{fom13.pk}/key-check/").json() == {"available": False, "rows": []}
