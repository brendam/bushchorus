"""storage.reclaimable(): which signed-off deployments it lists, and which it blocks."""
from __future__ import annotations

import pytest

from webapp import storage
from webapp.tests._helpers import LOC_1, LOC_2

pytestmark = pytest.mark.usefixtures("neutral_deployments")


def _state(monkeypatch, mapping):
    """Stub deployment_storage with a per-deployment storage summary."""
    def fake(dep, *_a, **_k):
        row = dict(mapping[dep["id"]])
        row.setdefault("on_disk_mb", 1000.0)
        row.setdefault("file_count", 10)
        row.setdefault("nas_file_count", 10)
        row.setdefault("nas_configured", True)
        row.setdefault("local_path", f"/local/{dep['id']}")
        row["id"] = dep["id"]
        return row
    monkeypatch.setattr(storage, "deployment_storage", fake)


def _ids(items):
    return [i["deployment_id"] for i in items]


def test_signed_off_local_and_fully_mirrored_is_reclaimable(monkeypatch):
    _state(monkeypatch, {LOC_1: {"state": "local", "on_nas": True,
                                 "file_count": 3160, "nas_file_count": 3160}})
    out = storage.reclaimable([{"deployment_id": LOC_1, "signed_off": True}])
    assert _ids(out["items"]) == [LOC_1]
    assert out["blocked"] == []


def test_not_signed_off_is_not_reclaimable(monkeypatch):
    _state(monkeypatch, {LOC_1: {"state": "local", "on_nas": True}})
    out = storage.reclaimable([{"deployment_id": LOC_1, "signed_off": False}])
    assert out["items"] == []
    assert out["blocked"] == []


def test_already_online_only_is_not_listed(monkeypatch):
    _state(monkeypatch, {LOC_1: {"state": "online-only", "on_nas": True}})
    out = storage.reclaimable([{"deployment_id": LOC_1, "signed_off": True}])
    assert out["items"] == []


def test_missing_nas_mirror_is_blocked(monkeypatch):
    _state(monkeypatch, {LOC_1: {"state": "local", "on_nas": False,
                                 "nas_file_count": 0}})
    out = storage.reclaimable([{"deployment_id": LOC_1, "signed_off": True}])
    assert out["items"] == []
    assert _ids(out["blocked"]) == [LOC_1]
    assert "no nas mirror" in out["blocked"][0]["reason"].lower()


def test_partial_nas_mirror_is_blocked_not_reclaimable(monkeypatch):
    _state(monkeypatch, {LOC_1: {"state": "local", "on_nas": True,
                                 "file_count": 3160, "nas_file_count": 2000}})
    out = storage.reclaimable([{"deployment_id": LOC_1, "signed_off": True}])
    assert out["items"] == []
    assert _ids(out["blocked"]) == [LOC_1]
    assert "incomplete" in out["blocked"][0]["reason"].lower()


def test_partial_local_state_still_reclaimable(monkeypatch):
    """A deployment with some files online-only still has local audio to remove."""
    _state(monkeypatch, {LOC_1: {"state": "partial", "on_nas": True}})
    out = storage.reclaimable([{"deployment_id": LOC_1, "signed_off": True}])
    assert _ids(out["items"]) == [LOC_1]


@pytest.mark.unknown_deployment
def test_unknown_deployment_is_ignored(monkeypatch):
    _state(monkeypatch, {LOC_1: {"state": "local", "on_nas": True}})
    out = storage.reclaimable([{"deployment_id": "nope/nowhere", "signed_off": True}])
    assert out["items"] == [] and out["blocked"] == []


def test_total_mb_sums_reclaimable_only(monkeypatch):
    _state(monkeypatch, {
        LOC_1: {"state": "local", "on_nas": True, "on_disk_mb": 16656.9},
        LOC_2: {"state": "online-only", "on_nas": True, "on_disk_mb": 26749.7},
    })
    out = storage.reclaimable([{"deployment_id": LOC_1, "signed_off": True},
                               {"deployment_id": LOC_2, "signed_off": True}])
    assert _ids(out["items"]) == [LOC_1]
    assert out["total_mb"] == pytest.approx(16656.9)


def test_report_carries_the_local_path_to_act_on(monkeypatch):
    _state(monkeypatch, {LOC_1: {"state": "local", "on_nas": True,
                                 "local_path": "/data/site-a/loc-1"}})
    out = storage.reclaimable([{"deployment_id": LOC_1, "signed_off": True}])
    assert out["items"][0]["local_path"].endswith("data/site-a/loc-1")


def test_unknown_nas_is_blocked_not_reclaimable(monkeypatch):
    _state(monkeypatch, {LOC_1: {"state": "local", "on_nas": None,
                                 "nas_readable": False, "nas_file_count": 0}})
    out = storage.reclaimable([{"deployment_id": LOC_1, "signed_off": True}])
    assert out["items"] == []
    assert _ids(out["blocked"]) == [LOC_1]
    reason = out["blocked"][0]["reason"].lower()
    assert "unreadable" in reason
    assert "no nas mirror" not in reason


def test_reclaimable_reports_no_mirror_when_no_nas_is_set(monkeypatch):
    _state(monkeypatch, {LOC_1: {"state": "local", "on_nas": None,
                                 "nas_configured": False}})
    r = storage.reclaimable([{"deployment_id": LOC_1, "signed_off": True}])
    assert r["items"] == []
    assert "no NAS mirror" in r["blocked"][0]["reason"]
