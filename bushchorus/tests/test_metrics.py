"""Tests for the vocal-event numbering in metrics."""
from __future__ import annotations

import pandas as pd

import config
import metrics

GAP = config.EVENT_GAP_S


def _rows(specs):
    """Detection rows from specs of deployment, species, start time and duration in seconds."""
    out = []
    for dep, sci, start, dur in specs:
        out.append({"deployment_id": dep, "scientific_name": sci,
                    "detection_datetime": start, "start_s": 0.0, "end_s": dur,
                    "common_name": sci, "location": dep})
    return pd.DataFrame(out)


def _event_ids_scan(df, gap_s=GAP):
    """A row-by-row reference implementation of add_event_ids."""
    df = df.copy()
    df["dt0"] = pd.to_datetime(df["detection_datetime"], utc=True, errors="coerce")
    df["event_id"] = -1
    timed = df[df["dt0"].notna()].sort_values(
        ["deployment_id", "scientific_name", "dt0"])
    eid, prev_key, prev_end, ids = 0, None, None, []
    for row in timed.itertuples():
        key = (row.deployment_id, row.scientific_name)
        start = row.dt0
        end = start + pd.to_timedelta(row.end_s - row.start_s, unit="s")
        new = key != prev_key or prev_end is None or \
            (start - prev_end).total_seconds() > gap_s
        if new:
            eid += 1
        ids.append(eid)
        prev_key, prev_end = key, (end if new or prev_end is None else max(prev_end, end))
    if ids:
        df.loc[timed.index, "event_id"] = ids
    return df["event_id"]


def _n_events(df):
    e = df[df["event_id"] >= 0]
    return e.groupby(["scientific_name", "event_id"]).ngroups


def test_gap_boundary_splits_and_merges():
    # A gap of exactly GAP seconds after the first segment's end merges. One second more splits.
    base = "2024-09-12T10:00:00+10:00"
    end1 = pd.Timestamp(base) + pd.to_timedelta(3, "s")
    merge_start = (end1 + pd.to_timedelta(GAP, "s")).isoformat()
    split_start = (end1 + pd.to_timedelta(GAP + 1, "s")).isoformat()

    merged = metrics.add_event_ids(_rows([
        ("d", "Sp", base, 3.0), ("d", "Sp", merge_start, 3.0)]))
    assert _n_events(merged) == 1

    split = metrics.add_event_ids(_rows([
        ("d", "Sp", base, 3.0), ("d", "Sp", split_start, 3.0)]))
    assert _n_events(split) == 2


def test_running_max_end_holds_across_overlap():
    base = pd.Timestamp("2024-09-12T10:00:00+10:00")
    second = base + pd.to_timedelta(1, "s")
    third = second + pd.to_timedelta(3 + GAP + 2, "s")
    rows = _rows([
        ("d", "Sp", base.isoformat(), 3 + 2 * GAP + 60.0),
        ("d", "Sp", second.isoformat(), 3.0),    # starts inside the first
        # Starts more than GAP after the second row's end and before the first row's end.
        ("d", "Sp", third.isoformat(), 3.0),
    ])
    out = metrics.add_event_ids(rows)
    assert _n_events(out) == 1


def test_separate_deployments_and_species_never_merge():
    rows = _rows([
        ("d1", "Sp", "2024-09-12T10:00:00+10:00", 3.0),
        ("d2", "Sp", "2024-09-12T10:00:01+10:00", 3.0),
        ("d1", "Other", "2024-09-12T10:00:01+10:00", 3.0),
    ])
    out = metrics.add_event_ids(rows)
    assert _n_events(out) == 3


def test_unparseable_datetime_is_ungrouped():
    rows = _rows([("d", "Sp", "2024-09-12T10:00:00+10:00", 3.0),
                  ("d", "Sp", "not-a-date", 3.0)])
    out = metrics.add_event_ids(rows)
    assert (out["event_id"] == -1).sum() == 1
    assert _n_events(out) == 1


def test_dt_utc_passthrough_matches_raw_parse():
    # add_event_ids reads a datetime dt_utc column in place of parsing detection_datetime.
    rows = _rows([("d", "Sp", "2024-09-12T10:00:00+10:00", 3.0),
                  ("d", "Sp", "2024-09-12T10:00:20+10:00", 3.0)])
    with_utc = rows.copy()
    with_utc["dt_utc"] = pd.to_datetime(with_utc["detection_datetime"], utc=True,
                                        errors="coerce")
    assert (metrics.add_event_ids(with_utc)["event_id"].tolist()
            == metrics.add_event_ids(rows)["event_id"].tolist())


def test_vectorised_matches_scan_on_pseudo_random_input():
    # A fixed list of start steps, alternating between two deployment and species pairs.
    # Every fifth row from the third lasts 40 s and overlaps the rows after it.
    specs, t = [], 0
    steps = [1, 4, 5, 6, 9, 2, 30, 3, 7, 5, 11, 1, 8, 4, 50, 2]
    for i, step in enumerate(steps):
        t += step
        dep = f"d{i % 2}"
        sci = f"Sp{i % 2}"
        start = (pd.Timestamp("2024-09-12T00:00:00+10:00")
                 + pd.to_timedelta(t, "s")).isoformat()
        specs.append((dep, sci, start, 40.0 if i % 5 == 2 else float(2 + (i % 4))))
    df = _rows(specs)
    got = metrics.add_event_ids(df)["event_id"]
    ref = _event_ids_scan(df)

    def partition(s):
        # The rows grouped by event_id, so any numbering of the events compares equal.
        return {frozenset(idx) for idx in s.groupby(s).groups.values()}

    assert partition(got) == partition(ref)


# --- local wall-clock binning ----------------------------------------------------------

def test_local_wallclock_drops_the_offset_and_keeps_the_wall_time():
    s = pd.Series(["2024-09-12T10:00:00+10:00", "2024-09-12T10:00:00Z",
                   "2024-09-12 10:00:00-05:30", "not-a-date"])
    out = metrics.local_wallclock(s)
    assert out.dt.tz is None
    assert out.iloc[:3].tolist() == [pd.Timestamp("2024-09-12 10:00:00")] * 3
    assert pd.isna(out.iloc[3])


def test_occupancy_bins_in_the_detection_offset_not_a_shared_zone():
    """Occupancy counts days and hours in each detection's own UTC offset."""
    rows = _rows([("d", "Sp", "2024-10-05T23:30:00+10:00", 3.0),
                  ("d", "Sp", "2024-10-06T00:30:00+11:00", 3.0)])
    out = metrics.species_occupancy(rows)
    assert out.loc["Sp", "days_present"] == 2
    assert out.loc["Sp", "hours_present"] == 2


def test_occupancy_by_deployment_splits_what_the_pooled_table_adds_up():
    rows = _rows([("a/x", "Sp", "2024-10-25T06:00:00+10:00", 3.0),
                  ("a/x", "Sp", "2024-10-25T06:20:00+10:00", 3.0),
                  ("a/y", "Sp", "2024-10-25T06:00:00+10:00", 3.0),
                  ("a/y", "Sp", "2024-10-26T06:00:00+10:00", 3.0)])
    out = metrics.species_occupancy_by_deployment(rows)
    assert out.index.names == ["deployment_id", "scientific_name"]
    assert out.loc[("a/x", "Sp"), "hours_present"] == 1
    assert out.loc[("a/y", "Sp"), "hours_present"] == 2
    assert out.loc[("a/y", "Sp"), "days_present"] == 2
    pooled = metrics.species_occupancy(rows)
    for col in ("days_present", "hours_present", "minutes_present"):
        assert out[col].sum() == pooled.loc["Sp", col]
    assert out.columns[0] == "common_name"


def test_activity_and_occupancy_keep_species_with_one_common_name_apart():
    rows = _rows([("a/x", "Genus one", "2024-10-25T06:00:00+10:00", 3.0),
                  ("a/x", "Genus two", "2024-10-25T07:00:00+10:00", 3.0)])
    rows["common_name"] = "Shared Name"
    for table in (metrics.species_activity(rows), metrics.species_occupancy(rows)):
        assert sorted(table.index) == ["Genus one", "Genus two"]
        assert table.index.name == "scientific_name"
        assert list(table["common_name"]) == ["Shared Name", "Shared Name"]
        assert table.columns[0] == "common_name"
