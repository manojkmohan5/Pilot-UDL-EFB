"""T7: deep links, and the client's sample files served for the Deep links page."""
import pytest

from . import rev

pytestmark = pytest.mark.django_db


def resolve(client, **params):
    return client.get("/api/public/resolve/", params)


def test_a_deep_link_opens_the_revision_in_force(efb):
    rev2 = rev("FM-S100", 2)
    body = resolve(efb, doc="FM-S100", node="fm100-p00673").json()
    assert body["revision"] == {"id": rev2.pk, "number": 2, "label": "15 JUL 2026", "state": "in_force", "effectiveDate": "2026-07-15"}
    assert (body["node"]["kind"], body["node"]["number"], body["node"]["topic"]["nodeId"]) == ("para", "03.10.1", "fm100-t0097")
    assert body["url"] == f"/library/FM-S100/rev/{rev2.pk}?node=fm100-p00673"


def test_a_date_picks_the_revision_in_force_that_day(efb):
    body = resolve(efb, doc="FM-S100", node="fm100-t0097", on="2026-12-01").json()
    assert (body["revision"]["number"], body["revision"]["state"]) == (3, "scheduled")


def test_no_revision_in_force(efb):
    r = resolve(efb, doc="FM-S100", node="fm100-p00673", on="2026-01-01")
    assert r.status_code == 404 and r.json()["detail"] == "No released revision of FM-S100 is in force on 2026-01-01."


def test_a_node_that_is_not_in_the_revision(efb):
    r = resolve(efb, doc="FM-S100", node="fm100-t9999")
    assert r.status_code == 404
    assert r.json()["detail"] == "Node fm100-t9999 is not in FM-S100 15 JUL 2026. It may be new in a later revision or removed."


@pytest.mark.parametrize(("params", "field"), [({"doc": "FM-S100"}, "node"), ({"node": "fm100-t0097"}, "doc"), ({"doc": "FM-S100", "node": "fm100-t0097", "on": "2026-1-1"}, "on")])
def test_a_missing_or_bad_parameter_is_named(efb, params, field):
    r = resolve(efb, **params)
    assert r.status_code == 400 and field in r.json()


def test_missing_sample_files_are_a_404(client_as, sample_set, settings, tmp_path):
    settings.SAMPLE_DATA_DIR = tmp_path
    r = client_as("alex.rivera").get("/api/release/samples/")
    assert r.status_code == 404 and "deep_link_samples.json" in r.json()["detail"]


def test_the_sample_files_are_served_to_signed_in_people(client_as, efb):
    body = client_as("alex.rivera").get("/api/release/samples/").json()
    assert len(body["deep_links"]["links"]) == 7 and len(body["annotation_cases"]["cases"]) == 4
    assert efb.get("/api/release/samples/").status_code in (401, 403)  # internal: a session, never a token
