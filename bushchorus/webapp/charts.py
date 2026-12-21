"""
charts.py — chart data for the index and species pages, computed from the detector
stores and returned as dicts the page draws. The index charts are cached on a stamp of
their inputs. The species charts are computed on each request.

Hours and days bin on dt_local, the wall-clock time in each detection's own UTC offset.
Events and the sun use dt_utc, the instant. Effort and event counts come from
scripts/metrics.py, so the app and the static reports agree.
"""
from __future__ import annotations

import copy
import sys
from datetime import datetime
from functools import lru_cache
from pathlib import Path

import pandas as pd

from . import db, settings, sun

config = settings.config

# Put scripts/ (beside webapp/) on sys.path for the metrics import.
_SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))
import metrics  # noqa: E402

# The columns the chart and metrics aggregations read, plus the confidence the synonym merge
# keeps the best row by. Formatted into the SELECT in load_df(), so the names must stay a
# literal, never a caller's value.
_CHART_COLUMNS = ("detection_datetime", "deployment_id", "scientific_name",
                  "common_name", "location", "start_s", "end_s", "lat", "lon", "confidence")


def _merge_synonyms(df: pd.DataFrame) -> pd.DataFrame:
    """One row per detector window after the synonym merge, under the canonical name. A
    remapped row takes the common name the store gives the canonical binomial."""
    if df.empty:
        return df
    canon = {s: db.canonical_sci(s) for s in df["scientific_name"].unique()}
    mapped = df["scientific_name"].map(canon)
    remapped = mapped != df["scientific_name"]
    if remapped.any():
        own = df.loc[~remapped].groupby("scientific_name")["common_name"].first()
        df = df.copy()
        df["scientific_name"] = mapped
        df["common_name"] = [
            (own.get(c) if r else n) or db.display_name_for(c, None)
            for c, n, r in zip(mapped, df["common_name"], remapped, strict=True)]
    return (df.sort_values("confidence", ascending=False)
              .drop_duplicates(["deployment_id", "file", "start_s", "scientific_name"])
              .sort_index())


def load_df(profile: str, scope_ids: list[str] | None,
            sci_names: list[str] | None = None,
            sci_exclude: bool = False) -> pd.DataFrame:
    """Scoped detections from *profile*'s store, one per window after the synonym merge,
    with the time columns of with_time_columns().

    For `scope_ids` and `sci_names`, None means no filter and an empty list matches no row.
    `sci_exclude` makes `sci_names` a NOT IN filter, and an empty list then excludes nothing."""
    params: list = []
    sql = "SELECT %s, file FROM detections WHERE 1=1" % ", ".join(_CHART_COLUMNS)
    if scope_ids is not None:
        if not scope_ids:
            sql += " AND 0"
        else:
            sql += " AND deployment_id IN (%s)" % ",".join("?" * len(scope_ids))
            params += scope_ids
    if sci_names is not None:
        if sci_names:
            op = "NOT IN" if sci_exclude else "IN"
            sql += f" AND scientific_name {op} (%s)" % ",".join("?" * len(sci_names))
            params += sci_names
        elif not sci_exclude:
            sql += " AND 0"
    with db.connect(profile) as con:
        df = pd.read_sql_query(sql, con, params=params)
    return with_time_columns(_merge_synonyms(df))


def with_time_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Adds dt_utc and dt_local (metrics.local_wallclock()) to *df* in place and returns it."""
    if df.empty:
        df["dt_utc"] = pd.Series(dtype="datetime64[ns, UTC]")
        df["dt_local"] = pd.Series(dtype="datetime64[ns]")
        return df
    df["dt_utc"] = pd.to_datetime(df["detection_datetime"], utc=True, errors="coerce")
    df["dt_local"] = metrics.local_wallclock(df["detection_datetime"])
    return df


def _aware(raw) -> datetime | None:
    """*raw* as an aware datetime, or None when it does not parse or carries no offset."""
    try:
        dt = datetime.fromisoformat(str(raw))
    except ValueError:
        return None
    return dt if dt.tzinfo is not None else None


def load_class_df(cls: str, scope_ids: list[str] | None,
                  sci_names_species: list[str] | None = None) -> pd.DataFrame:
    """A class's detections from all its detector stores, as one DataFrame. A call
    both detectors caught is two rows."""
    frames: list[pd.DataFrame] = []
    for prof in settings.class_detectors(cls):
        if sci_names_species is not None and prof == "perch":
            # Keep the species' names that are in this class's part of the Perch store.
            names, exclude = db.perch_class_filter(cls)
            keep = ([n for n in sci_names_species if n not in set(names)] if exclude
                    else [n for n in sci_names_species if n in set(names)])
            d = load_df(prof, scope_ids, sci_names=keep)
        elif sci_names_species is not None:
            d = load_df(prof, scope_ids, sci_names=sci_names_species)
        elif prof == "perch":
            names, exclude = db.perch_class_filter(cls)
            d = load_df(prof, scope_ids, sci_names=names, sci_exclude=exclude)
        else:
            d = load_df(prof, scope_ids)
        if not d.empty:
            frames.append(d)
    if not frames:
        # An empty frame with the same columns as a loaded one.
        return load_df(settings.profile_for_class(cls), [])
    return pd.concat(frames, ignore_index=True)


# Shade bins for the by-hour brightness histogram: each detection's sky
# brightness (sun.brightness, 0=night..1=day) is quantised into this many shades,
# and a bar renders its shades stacked dark->light, so an hour that is dark in
# winter and light in summer shows as two blocks.
BRIGHTNESS_BINS = 8


def _brightness_histogram(df: pd.DataFrame) -> dict:
    """Per-hour shade histogram for the by-hour chart."""
    hist = [[0] * BRIGHTNESS_BINS for _ in range(24)]
    unknown = [0] * 24
    need = {"dt_local", "detection_datetime", "deployment_id"}
    if df.empty or not need.issubset(df.columns):
        if not df.empty and "dt_local" in df.columns:
            hours = df["dt_local"].dropna().dt.hour.value_counts()
            unknown = [int(hours.get(h, 0)) for h in range(24)]
        return {"bins": BRIGHTNESS_BINS, "hist": hist, "unknown": unknown}
    d = df.dropna(subset=["dt_local"])
    for (dep, _day), g in d.groupby([d["deployment_id"],
                                     d["dt_local"].dt.date], sort=False):
        first = g.iloc[0]
        coords = sun._clip_coords({"deployment_id": dep,
                                   "lat": first.get("lat"), "lon": first.get("lon")})
        for raw, local in zip(g["detection_datetime"], g["dt_local"], strict=True):
            dt = _aware(raw)
            b = sun.brightness(dt, *coords) if coords and dt else None
            if b is None:
                unknown[local.hour] += 1
            else:
                hist[local.hour][min(BRIGHTNESS_BINS - 1, int(b * BRIGHTNESS_BINS))] += 1
    return {"bins": BRIGHTNESS_BINS, "hist": hist, "unknown": unknown}


def activity_by_hour(df: pd.DataFrame) -> dict:
    """Segment hits per local hour, for the by-hour chart."""
    counts = [0] * 24
    if not df.empty:
        hours = df["dt_local"].dropna().dt.hour.value_counts()
        counts = [int(hours.get(h, 0)) for h in range(24)]
    return {"labels": [f"{h:02d}" for h in range(24)], "values": counts,
            "brightness": _brightness_histogram(df)}


def over_time(df: pd.DataFrame) -> dict:
    """Segment hits per local calendar day."""
    if df.empty or df["dt_local"].dropna().empty:
        return {"labels": [], "values": []}
    days = df["dt_local"].dropna().dt.normalize()
    counts = days.value_counts().sort_index()
    full = pd.date_range(counts.index.min(), counts.index.max(), freq="D")
    counts = counts.reindex(full, fill_value=0)
    return {"labels": [d.strftime("%Y-%m-%d") for d in counts.index],
            "values": [int(v) for v in counts.values]}


def hits_vs_events(df: pd.DataFrame, n: int = 12,
                   names: dict[str, str] | None = None) -> dict:
    """Segment hits and vocal events for the *n* species with the most events."""
    if df.empty:
        return {"labels": [], "hits": [], "events": []}
    act = metrics.species_activity(df).head(n)
    names = names or {}
    return {"labels": [names.get(sci, common)
                       for sci, common in zip(act.index, act["common_name"], strict=True)],
            "hits": [int(v) for v in act["segment_hits"].values],
            "events": [int(v) for v in act["events"].values]}


def effort_hours(scope_ids: list[str] | None) -> dict:
    """Recorded hours per deployment in scope."""
    eff = metrics.recording_effort_hours()
    if eff.empty:
        return {"labels": [], "values": []}
    if scope_ids is not None:
        eff = eff[eff.index.isin(scope_ids)]
    eff = eff.sort_values(ascending=False)
    return {"labels": [db.humanise_location(d) for d in eff.index],
            "values": [round(float(v), 1) for v in eff.values]}


def class_top_species(cls: str, scope_ids: list[str] | None, n: int = 12,
                      rows: list[dict] | None = None) -> dict:
    """The top-*n* species chart, from the same db.species_rows_for_class rows as the
    species table; pass `rows` when the caller already has them."""
    if rows is None:
        rows = db.species_rows_for_class(cls, scope_ids)
    rows = rows[:n]
    return {"labels": [r["display_name"] for r in rows],
            "values": [int(r["total"]) for r in rows]}


def class_activity_by_hour(cls: str, scope_ids: list[str] | None) -> dict:
    """activity_by_hour() for a class, counted in SQL on the stored deployment-local `hour`."""
    by_hour = db.class_grouped_counts(cls, scope_ids, "hour")
    counts = [0] * 24
    for h, n in by_hour.items():
        if h is not None:
            counts[int(h)] = int(n)
    return {"labels": [f"{h:02d}" for h in range(24)], "values": counts}


def _location_payload(loc_counts: dict[str, int]) -> dict:
    """The by-location chart payload from per-deployment counts: bars in descending
    count order, each labelled with the deployment's location name (db.humanise_location)."""
    items = sorted(loc_counts.items(), key=lambda kv: (-kv[1], kv[0]))
    return {"labels": [db.humanise_location(k) for k, _ in items],
            "values": [int(v) for _, v in items]}


# --- Index-payload caching ------------------------------------------------------
# The two index payloads are cached per (class, scope), keyed on the stamps of the files
# they read: the detector stores, and inventory.csv for the effort chart.
def _inventory_stamp() -> tuple[str, int | None, int | None]:
    """The cache-key stamp of reports/inventory.csv, the effort chart's input."""
    inv = config.REPORTS / "inventory.csv"
    try:
        st = inv.stat()
        return (str(inv), st.st_mtime_ns, st.st_size)
    except OSError:
        return (str(inv), None, None)


def index_charts(cls: str, scope_ids: list[str] | None) -> dict:
    """The index page's SQL-computed charts, cached on the store and inventory stamps.
    Each call gets a deep copy. The hits-vs-events chart is index_events()."""
    scope_key = tuple(scope_ids) if scope_ids is not None else None
    stamp = (db.store_stamp(tuple(settings.class_detectors(cls))), _inventory_stamp())
    return copy.deepcopy(_index_charts_cached(cls, scope_key, stamp))


@lru_cache(maxsize=32)
def _index_charts_cached(cls: str, scope_key: tuple[str, ...] | None,
                         stamp: tuple) -> dict:
    scope_ids = list(scope_key) if scope_key is not None else None
    rows = db.species_rows_for_class(cls, scope_ids)
    loc_counts = db.class_grouped_counts(cls, scope_ids, "deployment_id")
    return {
        "top_species": class_top_species(cls, scope_ids, rows=rows),
        "activity_by_hour": class_activity_by_hour(cls, scope_ids),
        "location_comparison": _location_payload(loc_counts),
        "effort_hours": effort_hours(scope_ids),
        "total_detections": int(sum(loc_counts.values())),
        "species_count": len(rows),
    }


def index_events(cls: str, scope_ids: list[str] | None) -> dict:
    """The hits-vs-vocal-events chart, cached on the store stamps. Each call gets a deep
    copy."""
    scope_key = tuple(scope_ids) if scope_ids is not None else None
    stamp = db.store_stamp(tuple(settings.class_detectors(cls)))
    return copy.deepcopy(_index_events_cached(cls, scope_key, stamp))


@lru_cache(maxsize=32)
def _index_events_cached(cls: str, scope_key: tuple[str, ...] | None,
                         stamp: tuple) -> dict:
    scope_ids = list(scope_key) if scope_key is not None else None
    df = load_class_df(cls, scope_ids)
    names = {r["scientific_name"]: r["display_name"]
             for r in db.species_rows_for_class(cls, scope_ids)}
    return {"hits_vs_events": hits_vs_events(df, names=names)}


def species_charts(cls: str, common_name: str,
                   scope_ids: list[str] | None) -> dict:
    """The species page's by-hour and over-time charts. The URL's common name is
    resolved to its scientific name by the first detector store that knows it, and the
    class frame is filtered on that name's synonym set; an unknown name charts nothing."""
    sci = None
    for prof in settings.class_detectors(cls):
        s = db.scientific_for(prof, common_name)
        if s:
            sci = s
            break
    if sci is None:
        # sci_names_species=[] charts nothing; None would mean every species.
        df = load_class_df(cls, scope_ids, sci_names_species=[])
    else:
        df = load_class_df(cls, scope_ids,
                           sci_names_species=db.synonyms_of(db.canonical_sci(sci)))
    return {
        "activity_by_hour": activity_by_hour(df),
        "over_time": over_time(df),
    }
