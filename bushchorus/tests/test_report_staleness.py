"""Tests for the report staleness check."""
from __future__ import annotations

import os
import time
from pathlib import Path

import staleness


def _touch(path: Path, when: float) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("x")
    os.utime(path, (when, when))
    return path


NOW = time.time()
DAY = 86400.0


def test_report_newer_than_store_is_current(tmp_path):
    store = _touch(tmp_path / "detections.sqlite", NOW - 2 * DAY)
    report = _touch(tmp_path / "species_summary.csv", NOW - DAY)
    st = staleness.check_report(store, report)
    assert st["state"] == "current"
    assert st["stale"] is False


def test_report_older_than_store_is_stale(tmp_path):
    """behind_days is the gap between the store and report mtimes, in days."""
    store = _touch(tmp_path / "detections.sqlite", NOW - DAY)
    report = _touch(tmp_path / "species_summary.csv", NOW - 9 * DAY)
    st = staleness.check_report(store, report)
    assert st["state"] == "stale"
    assert st["stale"] is True
    assert st["behind_days"] >= 7


def test_missing_report_for_an_existing_store_is_surfaced(tmp_path):
    """A store with no report is `missing`, which counts as stale."""
    store = _touch(tmp_path / "detections.sqlite", NOW - DAY)
    st = staleness.check_report(store, tmp_path / "species_summary.csv")
    assert st["state"] == "missing"
    assert st["stale"] is True


def test_missing_store_is_not_a_staleness_finding(tmp_path):
    """No store gives `no-store`, which is never stale."""
    report = _touch(tmp_path / "species_summary.csv", NOW - DAY)
    st = staleness.check_report(tmp_path / "detections.sqlite", report)
    assert st["state"] == "no-store"
    assert st["stale"] is False


def test_same_mtime_is_current_not_stale(tmp_path):
    """A report written in the same second as its store counts as current."""
    store = _touch(tmp_path / "detections.sqlite", NOW - DAY)
    report = _touch(tmp_path / "species_summary.csv", NOW - DAY)
    assert staleness.check_report(store, report)["stale"] is False


def test_check_profiles_reports_every_profile(tmp_path):
    _touch(tmp_path / "results" / "birds" / "detections.sqlite", NOW - 2 * DAY)
    _touch(tmp_path / "reports" / "birds" / "species_summary.csv", NOW - DAY)
    _touch(tmp_path / "results" / "perch" / "detections.sqlite", NOW - DAY)
    # perch has a store but no species_summary.csv at all
    out = staleness.check_profiles(
        ["birds", "perch"],
        db_path=lambda p: tmp_path / "results" / p / "detections.sqlite",
        reports_dir=lambda p: tmp_path / "reports" / p)
    assert out["birds"]["state"] == "current"
    assert out["perch"]["state"] == "missing"
    assert staleness.any_stale(out) is True


def test_warnings_name_the_profile_and_the_remedy(tmp_path):
    _touch(tmp_path / "results" / "perch" / "detections.sqlite", NOW - DAY)
    out = staleness.check_profiles(
        ["perch"],
        db_path=lambda p: tmp_path / "results" / p / "detections.sqlite",
        reports_dir=lambda p: tmp_path / "reports" / p)
    lines = staleness.warning_lines(out)
    assert len(lines) == 1
    assert "perch" in lines[0]
    assert "step05_report.py" in lines[0]


def test_no_warnings_when_everything_is_current(tmp_path):
    _touch(tmp_path / "results" / "birds" / "detections.sqlite", NOW - 2 * DAY)
    _touch(tmp_path / "reports" / "birds" / "species_summary.csv", NOW - DAY)
    out = staleness.check_profiles(
        ["birds"],
        db_path=lambda p: tmp_path / "results" / p / "detections.sqlite",
        reports_dir=lambda p: tmp_path / "reports" / p)
    assert staleness.warning_lines(out) == []
    assert staleness.any_stale(out) is False


def test_the_guard_never_writes_or_rebuilds_anything(tmp_path):
    """A missing report is not created and the store is left in place."""
    store = _touch(tmp_path / "results" / "perch" / "detections.sqlite", NOW - DAY)
    reports = tmp_path / "reports" / "perch"
    reports.mkdir(parents=True)
    before = sorted(p.name for p in reports.iterdir())
    staleness.check_profiles(["perch"], db_path=lambda p: store,
                             reports_dir=lambda p: reports)
    assert sorted(p.name for p in reports.iterdir()) == before
    assert store.exists()
