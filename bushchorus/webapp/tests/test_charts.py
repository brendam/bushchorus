"""Tests for the chart payloads built from a detection DataFrame."""
from __future__ import annotations

import pandas as pd

from webapp import charts


def _df(rows):
    """A DataFrame of *rows*, with dt_local when the rows have detection_datetime."""
    df = pd.DataFrame(rows)
    if not df.empty and "detection_datetime" in df.columns:
        dt = pd.to_datetime(df["detection_datetime"], utc=True, errors="coerce")
        df["dt_local"] = dt.dt.tz_convert("Australia/Melbourne")
    return df


def test_activity_by_hour_always_24_bins():
    df = _df([{"detection_datetime": "2024-09-22T10:00:00+10:00"},
              {"detection_datetime": "2024-09-22T10:30:00+10:00"},
              {"detection_datetime": "2024-09-22T14:00:00+10:00"}])
    r = charts.activity_by_hour(df)
    assert len(r["values"]) == 24 and len(r["labels"]) == 24
    assert r["values"][10] == 2 and r["values"][14] == 1


def test_activity_by_hour_empty_df():
    r = charts.activity_by_hour(pd.DataFrame())
    assert r["values"] == [0] * 24 and len(r["labels"]) == 24


def test_over_time_gap_fills_missing_days():
    df = _df([{"detection_datetime": "2024-09-22T10:00:00+10:00"},
              {"detection_datetime": "2024-09-24T10:00:00+10:00"}])
    r = charts.over_time(df)
    assert r["labels"] == ["2024-09-22", "2024-09-23", "2024-09-24"]
    assert r["values"] == [1, 0, 1]


def test_over_time_empty_df():
    r = charts.over_time(pd.DataFrame())
    assert r["labels"] == [] and r["values"] == []


def test_hits_vs_events_empty_df():
    r = charts.hits_vs_events(pd.DataFrame())
    assert r["labels"] == [] and r["hits"] == [] and r["events"] == []


def test_effort_hours_scope_filters_and_sorts_desc(monkeypatch):
    # recording_effort_hours() otherwise reads reports/inventory.csv.
    eff = pd.Series({"loc-1": 3.04, "loc-2": 10.2, "loc-3": 5.6})
    monkeypatch.setattr(charts.metrics, "recording_effort_hours", lambda: eff)
    r = charts.effort_hours(None)
    # labels are db.humanise_location() names, by hours descending
    assert r["labels"] == ["Loc 2", "Loc 3", "Loc 1"]
    assert r["values"] == [10.2, 5.6, 3.0]                 # 3.04 rounded to 1 dp
    scoped = charts.effort_hours(["loc-1", "loc-2"])
    assert scoped["labels"] == ["Loc 2", "Loc 1"]


def test_effort_hours_empty_when_no_inventory(monkeypatch):
    monkeypatch.setattr(charts.metrics, "recording_effort_hours",
                        lambda: pd.Series(dtype=float))
    r = charts.effort_hours(None)
    assert r["labels"] == [] and r["values"] == []
