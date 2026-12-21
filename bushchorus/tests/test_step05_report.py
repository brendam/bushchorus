"""Tests for the files step05_report.main() writes."""
from __future__ import annotations

import csv
import sys

import config
import detstore
import step05_report

COLS = ["site", "location", "deployment_id", "file", "detection_datetime", "date", "hour",
        "start_s", "end_s", "scientific_name", "common_name", "confidence"]


def _row(minute: int, second: int, sci: str, common: str, conf: float) -> dict:
    return dict(zip(COLS, [
        "site-a", "loc-1", "site-a/loc-1", "f1.WAV",
        f"2024-09-12T06:{minute:02d}:{second:02d}+10:00", "2024-09-12", 6,
        float(second), float(second + 3), sci, common, conf], strict=True))


def test_main_writes_the_tables_and_charts_for_a_small_store(tmp_path, monkeypatch):
    store = tmp_path / "detections.sqlite"
    detstore.build_detections_db(store, [
        _row(0, 0, "Corvus mellori", "Little Raven", 0.9),
        _row(0, 3, "Corvus mellori", "Little Raven", 0.7),
        _row(5, 0, "Corvus mellori", "Little Raven", 0.8),
        _row(0, 0, "Anas superciliosa", "Pacific Black Duck", 0.6)], COLS)
    reports = tmp_path / "reports" / "birds"
    monkeypatch.setattr(config, "db_path", lambda profile: store)
    monkeypatch.setattr(config, "reports_dir", lambda profile: reports)
    monkeypatch.setattr(config, "REPORTS", tmp_path / "reports")
    monkeypatch.setattr(step05_report.staleness, "check_profiles", lambda profiles: {})
    monkeypatch.setattr(sys, "argv", ["step05_report.py", "--profile", "birds"])

    step05_report.main()

    assert len(list(reports.glob("*.csv"))) == 8
    assert len(list(reports.glob("*.png"))) == 5
    with (reports / "species_summary.csv").open(newline="") as f:
        summary = {r["scientific_name"]: r for r in csv.DictReader(f)}
    assert summary["Corvus mellori"]["detections"] == "3"
    assert summary["Corvus mellori"]["max_conf"] == "0.9"
    with (reports / "species_activity.csv").open(newline="") as f:
        activity = {r["scientific_name"]: r for r in csv.DictReader(f)}
    assert activity["Corvus mellori"]["events"] == "2"


def test_the_tables_name_a_species_as_the_review_app_does(tmp_path, monkeypatch):
    store = tmp_path / "detections.sqlite"
    detstore.build_detections_db(store, [
        _row(0, 0, "Vulpes vulpes", "Vulpes vulpes", 0.9),
        _row(0, 3, "Colluricincla harmonica", "Gray Shrikethrush", 0.7),
        _row(5, 0, "Corvus mellori", "Little Raven", 0.8)], COLS)
    common = tmp_path / "species_common.csv"
    common.write_text("scientific_name,common_name\nVulpes vulpes,Red Fox\n")
    overrides = tmp_path / "common_overrides.csv"
    overrides.write_text("scientific_name,common_name\n"
                         "Colluricincla harmonica,Grey Shrike-thrush\n")
    reports = tmp_path / "reports" / "perch"
    monkeypatch.setattr(config, "db_path", lambda profile: store)
    monkeypatch.setattr(config, "reports_dir", lambda profile: reports)
    monkeypatch.setattr(config, "REPORTS", tmp_path / "reports")
    monkeypatch.setattr(config, "species_common_path", lambda: common)
    monkeypatch.setattr(config, "species_common_overrides_path", lambda: overrides)
    monkeypatch.setattr(step05_report.staleness, "check_profiles", lambda profiles: {})
    monkeypatch.setattr(sys, "argv", ["step05_report.py", "--profile", "perch"])

    step05_report.main()

    want = {"Vulpes vulpes": "Red Fox", "Colluricincla harmonica": "Grey Shrike-thrush",
            "Corvus mellori": "Little Raven"}
    for table in ("species_summary.csv", "species_by_deployment.csv", "species_by_hour.csv",
                  "species_activity.csv", "species_occupancy.csv",
                  "species_occupancy_by_deployment.csv"):
        with (reports / table).open(newline="") as f:
            got = {r["scientific_name"]: r["common_name"] for r in csv.DictReader(f)}
        assert got == want, table


def test_daily_counts_leave_a_gap_on_a_date_with_no_detection():
    import math

    import pandas as pd
    df = pd.DataFrame({"date": ["2024-09-12", "2024-09-12", "2024-09-15"]})
    counts = step05_report.daily_counts(df)
    assert list(pd.DatetimeIndex(counts.index).strftime("%Y-%m-%d")) == [
        "2024-09-12", "2024-09-13", "2024-09-14", "2024-09-15"]
    assert counts.iloc[0] == 2 and counts.iloc[3] == 1
    assert math.isnan(counts.iloc[1]) and math.isnan(counts.iloc[2])


def test_window_seconds_is_the_usual_window_length():
    import pandas as pd
    df = pd.DataFrame({"start_s": [0.0, 5.0, 50.0], "end_s": [5.0, 10.0, 52.5]})
    assert step05_report.window_seconds(df) == 5.0


def test_a_deployment_with_recorded_hours_and_no_detection_gets_zeros(tmp_path, monkeypatch):
    store = tmp_path / "detections.sqlite"
    detstore.build_detections_db(store, [_row(0, 0, "Corvus mellori", "Little Raven", 0.9)],
                                 COLS)
    reports = tmp_path / "reports" / "birds"
    (tmp_path / "reports").mkdir()
    (tmp_path / "reports" / "inventory.csv").write_text(
        "deployment_id,source,skip,sample_rate,size_bytes\n"
        f"site-a/loc-1,audiomoth,False,48000,{44 + 48000 * 2 * 3600}\n"
        f"site-a/loc-2,audiomoth,False,48000,{44 + 48000 * 2 * 3600}\n")
    monkeypatch.setattr(config, "db_path", lambda profile: store)
    monkeypatch.setattr(config, "reports_dir", lambda profile: reports)
    monkeypatch.setattr(config, "REPORTS", tmp_path / "reports")
    monkeypatch.setattr(step05_report.staleness, "check_profiles", lambda profiles: {})
    monkeypatch.setattr(sys, "argv", ["step05_report.py", "--profile", "birds"])

    step05_report.main()

    with (reports / "effort_by_deployment.csv").open(newline="") as f:
        rows = {r["deployment_id"]: r for r in csv.DictReader(f)}
    assert rows["site-a/loc-1"]["segment_hits"] == "1"
    assert rows["site-a/loc-1"]["segment_hits_per_rec_hour"] == "1.0"
    quiet = rows["site-a/loc-2"]
    assert (quiet["segment_hits"], quiet["events"], quiet["hours_present"]) == ("0", "0", "0")
    assert quiet["segment_hits_per_rec_hour"] == "0.0" and quiet["recorded_hours"] == "1.0"


def test_two_sites_sharing_a_location_name_stay_apart(tmp_path, monkeypatch):
    a = _row(0, 0, "Corvus mellori", "Little Raven", 0.9)
    b = dict(a, site="site-b", deployment_id="site-b/loc-1")
    store = tmp_path / "detections.sqlite"
    detstore.build_detections_db(store, [a, b], COLS)
    reports = tmp_path / "reports" / "birds"
    monkeypatch.setattr(config, "db_path", lambda profile: store)
    monkeypatch.setattr(config, "reports_dir", lambda profile: reports)
    monkeypatch.setattr(config, "REPORTS", tmp_path / "reports")
    monkeypatch.setattr(step05_report.staleness, "check_profiles", lambda profiles: {})
    monkeypatch.setattr(sys, "argv", ["step05_report.py", "--profile", "birds"])

    step05_report.main()

    with (reports / "species_by_deployment.csv").open(newline="") as f:
        header = next(csv.reader(f))
    assert header[2:] == ["site-a/loc-1", "site-b/loc-1"]
    for table in ("species_summary.csv", "species_activity.csv"):
        with (reports / table).open(newline="") as f:
            row = next(csv.DictReader(f))
        assert row["deployments"] == "2", table
    with (reports / "detections_by_date.csv").open(newline="") as f:
        rows = list(csv.DictReader(f))
    assert sorted(r["deployment_id"] for r in rows) == ["site-a/loc-1", "site-b/loc-1"]


def test_deployment_comparison_is_per_recorded_hour_for_the_effort_rows():
    import pandas as pd
    df = pd.DataFrame({
        "deployment_id": ["a/x"] * 4 + ["a/y"] * 2 + ["a/adhoc"],
        "scientific_name": ["s1", "s1", "s2", "s3", "s1", "s1", "s9"]})
    eff = pd.DataFrame({"recorded_hours": [2.0, 0.5, 4.0],
                        "segment_hits": [4, 2, 0],
                        "segment_hits_per_rec_hour": [2.0, 4.0, 0.0]},
                       index=pd.Index(["a/x", "a/y", "a/quiet"], name="deployment_id"))
    out = step05_report.deployment_comparison(df, eff)
    assert list(out.columns) == ["segment_hits_per_rec_hour", "species"]
    assert list(out.index) == ["a/quiet (4.0 h)", "a/x (2.0 h)", "a/y (0.5 h)"]
    assert list(out["segment_hits_per_rec_hour"]) == [0.0, 2.0, 4.0]
    assert list(out["species"]) == [0, 3, 1]


def test_deployment_comparison_falls_back_to_raw_hits_without_recorded_hours():
    import pandas as pd
    df = pd.DataFrame({"deployment_id": ["a/x", "a/x", "a/y"],
                       "scientific_name": ["s1", "s2", "s1"]})
    eff = pd.DataFrame({"recorded_hours": [float("nan")] * 2, "segment_hits": [2, 1],
                        "segment_hits_per_rec_hour": [float("nan")] * 2},
                       index=pd.Index(["a/x", "a/y"], name="deployment_id"))
    out = step05_report.deployment_comparison(df, eff)
    assert list(out.columns) == ["segment_hits", "species"]
    assert list(out.index) == ["a/y", "a/x"]
    assert list(out["segment_hits"]) == [1, 2] and list(out["species"]) == [1, 2]
