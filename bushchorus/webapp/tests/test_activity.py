"""Tests for the in-memory reviewer activity record and /api/activity."""
from __future__ import annotations

import pytest

from webapp import activity, reviews, settings
from webapp.tests.test_identity import access, sam  # noqa: F401  (fixtures)


@pytest.fixture(autouse=True)
def _fresh():
    activity.reset()
    yield
    activity.reset()


def test_touch_records_requests_and_saves_separately():
    activity.touch("sam", "Sam", "/species/X", "GET", now=100.0)
    activity.touch("sam", "Sam", "/api/verdict", "POST", now=130.0)
    activity.touch("reviewer-a", "Reviewer A", "/?cls=bird", "GET", now=140.0)
    snap = activity.snapshot(now=160.0)
    by = {r["reviewer_id"]: r for r in snap["reviewers"]}
    assert by["sam"]["display"] == "Sam"
    assert by["sam"]["seconds_since_request"] == 30 and by["sam"]["seconds_since_save"] == 30
    assert by["sam"]["last_path"] == "/api/verdict"
    assert by["reviewer-a"]["seconds_since_request"] == 20
    assert by["reviewer-a"]["seconds_since_save"] is None
    assert snap["uptime_s"] >= 0


def test_health_checks_and_static_assets_are_not_activity():
    for path in ("/healthz", "/static/app.js", "/favicon.ico"):
        activity.touch("reviewer-a", "Reviewer A", path, "GET", now=1.0)
    assert activity.snapshot(now=2.0)["reviewers"] == []
    # Audio and page requests are activity.
    activity.touch("reviewer-a", "Reviewer A", "/audio/clip?x=1", "GET", now=3.0)
    assert [r["reviewer_id"] for r in activity.snapshot(now=4.0)["reviewers"]] == ["reviewer-a"]


def test_middleware_records_everyone_and_the_endpoint_is_owner_only(client, review_dir, access, sam):  # noqa: F811,E501
    client.get("/?cls=bird&scope=all", headers=sam)
    client.get("/?cls=bird&scope=all")  # no Access header: settings.REVIEWER_ID
    r = client.get("/api/activity")
    assert r.status_code == 200
    snap = r.json()
    assert snap["me"] == settings.REVIEWER_ID
    ids = {x["reviewer_id"] for x in snap["reviewers"]}
    assert {"sam", settings.REVIEWER_ID} <= ids
    sam_row = next(x for x in snap["reviewers"] if x["reviewer_id"] == "sam")
    assert sam_row["display"] == "Sam" and sam_row["seconds_since_request"] < 5
    assert sam_row["seconds_since_save"] is None
    assert client.get("/api/activity", headers=sam).status_code == 403
    # /healthz does not count as the owner's activity.
    before = client.get("/api/activity").json()
    client.get("/healthz")
    after = client.get("/api/activity").json()
    me_before = next(x for x in before["reviewers"] if x["reviewer_id"] == snap["me"])
    me_after = next(x for x in after["reviewers"] if x["reviewer_id"] == snap["me"])
    assert me_after["last_path"] == me_before["last_path"] == "/api/activity"


def test_a_save_updates_last_save(client, review_dir):
    clip = client.get("/species/Buff-rumped%20Thornbill?cls=bird&scope=all&mode=all&n=1").text
    import re
    m = re.search(r'data-profile="([^"]+)"[^>]*data-deployment="([^"]+)"[^>]*data-file="([^"]+)"'
                  r'[^>]*data-start="([^"]+)"[^>]*data-end="([^"]+)"', clip)
    assert m
    prof, dep, file, start, end = m.groups()
    body = {"profile": prof, "deployment_id": dep, "file": file, "start_s": float(start),
            "end_s": float(end), "scientific_name": "Acanthiza reguloides", "verdict": "likely"}
    r = client.post("/api/verdict", json=body)
    assert r.status_code == 200, r.text
    me = next(x for x in client.get("/api/activity").json()["reviewers"]
              if x["reviewer_id"] == reviews.current_reviewer().reviewer_id
              or x["reviewer_id"] == settings.REVIEWER_ID)
    assert me["seconds_since_save"] is not None and me["seconds_since_save"] < 5
