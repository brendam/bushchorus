"""Counting units derived from the detection store's segment hits.

A detection row is one analyser segment that scored at or above MIN_CONF, so one call
can span several rows. This module derives vocal activity (call seconds, and events:
one species' detections at one deployment merged across gaps up to
config.EVENT_GAP_S), occupancy (day, hour and minute bins with a detection), and
recorded hours per deployment from the inventory. The method is in
docs/counting-units.md.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import config

# AudioMoth WAV layout for bytes to seconds: a 44-byte header, then 16-bit mono PCM.
_WAV_HEADER_BYTES = 44
_WAV_SAMPLE_WIDTH = 2


def local_wallclock(detection_datetime: pd.Series) -> pd.Series:
    """Each detection_datetime as a naive wall-clock time in its own UTC offset.
    pd.to_datetime raises on a column of mixed offsets, so the offset is stripped first.
    Unparseable values give NaT."""
    text = detection_datetime.astype(str).str.replace(r"(Z|[+-]\d{2}:?\d{2})$", "",
                                                      regex=True)
    return pd.to_datetime(text, errors="coerce", format="ISO8601")


def add_event_ids(df: pd.DataFrame, gap_s: float = config.EVENT_GAP_S) -> pd.DataFrame:
    """Copy of *df* with an ``event_id`` numbering each species' vocal events per deployment.
    A detection opens a new event when it starts more than *gap_s* after the latest
    segment end before it. Rows whose ``detection_datetime`` fails to parse get -1."""
    df = df.copy()
    if "dt_utc" in df.columns and pd.api.types.is_datetime64_any_dtype(df["dt_utc"]):
        # dt_utc from charts.with_time_columns() is already parsed in UTC.
        df["dt0"] = df["dt_utc"]
    else:
        df["dt0"] = pd.to_datetime(df["detection_datetime"], utc=True, errors="coerce")
    df["event_id"] = -1

    timed = df[df["dt0"].notna()].sort_values(
        ["deployment_id", "scientific_name", "dt0"])
    if timed.empty:
        return df

    # The group-wide cummax of seg_end equals the within-event maximum: each new event
    # starts after the previous one's latest end. cumsum numbers events across groups.
    seg_end = timed["dt0"] + pd.to_timedelta(
        timed["end_s"] - timed["start_s"], unit="s")
    grp = [timed["deployment_id"], timed["scientific_name"]]
    prev_end = seg_end.groupby(grp).cummax().groupby(grp).shift()
    new_event = prev_end.isna() | (
        (timed["dt0"] - prev_end).dt.total_seconds() > gap_s)
    df.loc[timed.index, "event_id"] = new_event.cumsum().astype(int)
    return df


def species_activity(df: pd.DataFrame,
                     gap_s: float = config.EVENT_GAP_S) -> pd.DataFrame:
    """Per-species segment hits, call seconds, events and event durations, sorted by
    events. Rows with no parsed time count in segment_hits and call_seconds but in no
    event."""
    d = add_event_ids(df, gap_s)
    d["seg_seconds"] = d["end_s"] - d["start_s"]
    d["seg_end0"] = d["dt0"] + pd.to_timedelta(d["seg_seconds"], unit="s")

    # Start and end of each event, over timed rows only.
    ev = d[d["event_id"] >= 0]
    ev_dur = (ev.groupby(["scientific_name", "event_id"])
                .agg(ev_start=("dt0", "min"),
                     ev_end=("seg_end0", "max"))
                .reset_index())
    ev_dur["ev_seconds"] = (ev_dur["ev_end"] - ev_dur["ev_start"]).dt.total_seconds()

    per_species_events = ev_dur.groupby("scientific_name").agg(
        events=("event_id", "nunique"),
        mean_event_seconds=("ev_seconds", "mean"),
        longest_event_seconds=("ev_seconds", "max"))

    base = d.groupby("scientific_name").agg(
        common_name=("common_name", "first"),
        segment_hits=("scientific_name", "size"),
        call_seconds=("seg_seconds", "sum"),
        deployments=("deployment_id", "nunique"))

    out = base.join(per_species_events, how="left")
    out["events"] = out["events"].fillna(0).astype(int)
    out["hits_per_event"] = (out["segment_hits"] /
                             out["events"].replace(0, pd.NA))
    return out.sort_values("events", ascending=False).round(2)


_PRESENCE = dict(days_present=("daybin", "nunique"),
                 hours_present=("hourbin", "nunique"),
                 minutes_present=("minbin", "nunique"))


def _presence_bins(df: pd.DataFrame) -> pd.DataFrame:
    d = df.copy()
    d["dt0"] = local_wallclock(d["detection_datetime"])
    d = d[d["dt0"].notna()]
    # Bins are scoped per deployment so the same hour at two locations counts twice.
    dep = d["deployment_id"]
    d["daybin"] = dep + "|" + d["dt0"].dt.strftime("%Y-%m-%d")
    d["hourbin"] = dep + "|" + d["dt0"].dt.strftime("%Y-%m-%d %H")
    d["minbin"] = dep + "|" + d["dt0"].dt.strftime("%Y-%m-%d %H:%M")
    return d


def species_occupancy(df: pd.DataFrame) -> pd.DataFrame:
    """Per-species occupancy: counts of the local-time day, hour and minute bins with a
    detection."""
    out = _presence_bins(df).groupby("scientific_name").agg(
        common_name=("common_name", "first"), **_PRESENCE)
    return out.sort_values("minutes_present", ascending=False)


def species_occupancy_by_deployment(df: pd.DataFrame) -> pd.DataFrame:
    """Per-species occupancy within each deployment."""
    out = _presence_bins(df).groupby(["deployment_id", "scientific_name"]).agg(
        common_name=("common_name", "first"), **_PRESENCE)
    return out.sort_values(["deployment_id", "minutes_present"], ascending=[True, False])


def recording_effort_hours() -> pd.Series:
    """Recorded hours per deployment, from the WAV file sizes in inventory.csv."""
    inv = config.REPORTS / "inventory.csv"
    if not inv.exists():
        return pd.Series(dtype=float)
    df = pd.read_csv(inv)
    df = df[~df["skip"].astype(bool)].copy()
    # Effort counts only sources marked effort_comparable in config.SOURCE_TYPES.
    comparable = {s for s, c in config.SOURCE_TYPES.items() if c["effort_comparable"]}
    df = df[df["source"].fillna(config.DEFAULT_SOURCE).isin(comparable)].copy()
    df["sample_rate"] = pd.to_numeric(df["sample_rate"], errors="coerce")
    df = df[df["sample_rate"] > 0]
    secs = ((df["size_bytes"] - _WAV_HEADER_BYTES).clip(lower=0)
            / (df["sample_rate"] * _WAV_SAMPLE_WIDTH))
    return (df.assign(secs=secs).groupby("deployment_id")["secs"].sum() / 3600.0)
