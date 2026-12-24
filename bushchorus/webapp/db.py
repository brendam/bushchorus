"""
db.py — read-only access to the per-profile detection stores (config.db_path()).

Queries take a `scope`: a list of deployment ids, or None for all data
(settings.scope_deployment_ids). Species are matched across stores on the canonical
scientific name (canonical_sci()). Also here: the taxonomic class map, the display-name,
synonym and advisory tables, clip candidate selection and the scaling indexes.
"""
from __future__ import annotations

import copy
import csv
import logging
import sqlite3
from contextlib import contextmanager
from functools import lru_cache

from . import settings

config = settings.config  # the pipeline's config.py
log = logging.getLogger(__name__)


# --- Taxonomic class map -------------------------------------------------------
@lru_cache(maxsize=1)
def _species_class() -> dict[str, str]:
    """The class map (config.species_class_path(), built by build_species_class.py)."""
    path = config.species_class_path()
    out: dict[str, str] = {}
    if path.exists():
        with open(path, newline="", encoding="utf-8") as fh:
            reader = csv.reader(fh)
            next(reader, None)                       # header
            for row in reader:
                if len(row) >= 2 and row[0]:
                    out[row[0]] = row[1]
    return out


def class_of(scientific_name: str) -> str:
    """Taxonomic class for a species ('other' if unmapped)."""
    classes = _species_class()
    return next((classes[s] for s in (scientific_name, *synonyms_of(scientific_name))
                 if s in classes), "other")


def multi_class(profile: str) -> bool:
    """Whether *profile* serves more than one class in config.CLASS_DETECTORS."""
    return settings.class_for_profile(profile) is None


def class_filter(cls: str) -> tuple[list[str], bool]:
    """The scientific names that slice a multi-class store to *cls* in SQL, and whether to
    exclude them: the class's species (IN), or for 'other' every species mapped to a
    named class (NOT IN), so unmapped species land in 'other' like class_of()."""
    m = _species_class()
    if cls == "other":
        return [s for s, c in m.items() if c != "other"], True
    return [s for s, c in m.items() if c == cls], False


# Common names for display, where a store's common_name is the scientific name.
def _read_common_csv(path) -> dict[str, str]:
    """A two-column CSV keyed on its first column, skipping the header and '#' comment
    lines."""
    out: dict[str, str] = {}
    if path.exists():
        with open(path, newline="", encoding="utf-8") as fh:
            reader = csv.reader(fh)
            next(reader, None)                       # header
            for row in reader:
                if len(row) >= 2 and row[0] and not row[0].lstrip().startswith("#"):
                    out[row[0]] = row[1]
    return out


@lru_cache(maxsize=1)
def _species_common_overrides() -> dict[str, str]:
    """Curated display-name corrections, from common_overrides.csv."""
    return _read_common_csv(config.species_common_overrides_path())


@lru_cache(maxsize=1)
def _species_common() -> dict[str, str]:
    """Display names from species_common.csv (ALA), with common_overrides.csv applied
    over them."""
    out = _read_common_csv(config.species_common_path())
    out.update(_species_common_overrides())
    return out


# --- Cross-detector scientific-name synonyms -----------------------------------
# A raw scientific name mapped to the canonical name it merges into. The canonical name is
# the key species are grouped on across detector stores.
@lru_cache(maxsize=1)
def _synonyms() -> dict[str, str]:
    """The synonym map, from synonyms.csv."""
    return _read_common_csv(config.synonyms_path())


def canonical_sci(scientific_name: str) -> str:
    """The canonical scientific name for *scientific_name*, itself when it has no synonym."""
    return _synonyms().get(scientific_name, scientific_name)


@lru_cache(maxsize=1)
def _synonyms_reverse() -> dict[str, list[str]]:
    """Every name of each merged species, keyed on the canonical name (included)."""
    out: dict[str, list[str]] = {}
    for raw, canon in _synonyms().items():
        out.setdefault(canon, [canon])
        if raw not in out[canon]:
            out[canon].append(raw)
    return out


def synonyms_of(scientific_name: str) -> list[str]:
    """The canonical name plus every synonym of the species *scientific_name* belongs to;
    just the name itself when it has none."""
    return _synonyms_reverse().get(canonical_sci(scientific_name),
                                   [canonical_sci(scientific_name)])


RELABEL_KINDS = ("taxonomy", "spelling", "relabel")


@lru_cache(maxsize=1)
def relabels() -> list[dict[str, str]]:
    """The relabel rows of synonyms.csv: detector labels shown under another species' name."""
    out: list[dict[str, str]] = []
    path = config.synonyms_path()
    if path.exists():
        with open(path, newline="", encoding="utf-8") as fh:
            reader = csv.reader(fh)
            next(reader, None)                       # header
            for row in reader:
                if (len(row) >= 5 and row[0] and not row[0].lstrip().startswith("#")
                        and row[2] == "relabel"):
                    out.append({"scientific_name": row[0], "canonical_name": row[1],
                                "detector": row[3], "note": row[4]})
    return out


def display_name_for(scientific_name: str, common_name: str | None) -> str:
    """The common name to display for a species, from common_overrides.csv, the store's
    own common_name, then species_common.csv. Display only; the stored common_name stays
    the key for URLs, queries and asset lookups."""
    override = _species_common_overrides().get(scientific_name)
    if override:
        return override
    if common_name and common_name != scientific_name:
        return common_name
    return _species_common().get(scientific_name) or scientific_name


# --- Per-species advisories ----------------------------------------------------
@lru_cache(maxsize=1)
def _advisories() -> dict[str, str]:
    """The advisories, from advisories.csv."""
    return _read_common_csv(config.advisories_path())


def advisory_for(scientific_name: str) -> str | None:
    """The curated advisory for a species, or None; looked up by the raw name, then the
    canonical one."""
    adv = _advisories()
    return adv.get(scientific_name) or adv.get(canonical_sci(scientific_name))


def has_advisories() -> bool:
    """Whether any species advisory text is loaded from the advisories CSV."""
    return bool(_advisories())


_SMALL_WORDS = {"at", "of", "the", "and", "a", "an", "to", "by", "on", "in"}


def humanise_location(deployment_id: str) -> str:
    """The location part of a deployment_id as a title-case label, with the joining
    words (_SMALL_WORDS) lowercase after the first."""
    loc = deployment_id.rsplit("/", 1)[-1]
    words = loc.split("-")
    return " ".join(w if i > 0 and w in _SMALL_WORDS else w.capitalize()
                    for i, w in enumerate(words))


@contextmanager
def connect(profile: str):
    """Read-only connection to a profile's detections.sqlite. A missing store raises
    FileNotFoundError, which the multi-store loops catch."""
    path = config.db_path(profile)
    if not path.exists():
        raise FileNotFoundError(
            f"no detection store for profile {profile!r} at {path}")
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        yield con
    finally:
        con.close()


@contextmanager
def _read_on(profile: str, con):
    """The caller's connection *con*, left open, or when it is None one of our own, closed
    on exit."""
    if con is not None:
        yield con
    else:
        with connect(profile) as own:
            yield own


def _scope_clause(scope_ids: list[str] | None, params: list) -> str:
    """Return a SQL fragment (possibly empty) restricting to scope deployments,
    appending bind params. Always usable after a 'WHERE 1=1'."""
    if scope_ids is None:
        return ""
    if not scope_ids:                       # an empty scope matches nothing
        return " AND 0"
    params += scope_ids
    return " AND deployment_id IN (%s)" % ",".join("?" * len(scope_ids))


# --- Sorting -------------------------------------------------------------------
# The sort modes the index offers; app.py applies them.
SORTS = ("frequency", "recent", "accept", "likely", "uncertain", "reject",
         "not-reviewed")
DEFAULT_SORT = "frequency"


def scientific_for(profile: str, common_name: str) -> str | None:
    """The scientific name a detector store records for *common_name*, or None."""
    with connect(profile) as con:
        row = con.execute(
            "SELECT MAX(scientific_name) AS s FROM detections WHERE common_name = ?",
            [common_name]).fetchone()
    return row["s"] if row and row["s"] else None


def common_for(profile: str, scientific_name: str) -> str | None:
    """The common name a detector store records for *scientific_name*, or None. None too
    when the detector has no store."""
    try:
        with connect(profile) as con:
            row = con.execute(
                "SELECT MAX(common_name) AS c FROM detections WHERE scientific_name = ?",
                [scientific_name]).fetchone()
    except FileNotFoundError:
        return None
    return row["c"] if row and row["c"] else None


# A detection's window as one SQL expression. COUNT(DISTINCT) over it counts a window
# labelled under two synonyms once.
_WINDOW_SQL = "deployment_id || '|' || file || '|' || start_s"


def one_per_window(rows: list[dict]) -> list[dict]:
    """*rows* from one detector store, the highest-confidence row kept for each window."""
    best: dict[tuple, dict] = {}
    for r in rows:
        key = (r["deployment_id"], r["file"], r["start_s"])
        cur = best.get(key)
        if cur is None or (r["confidence"] or 0) > (cur["confidence"] or 0):
            best[key] = r
    return list(best.values())


def species_detail_by_sci(profile: str, sci_names: list[str],
                          scope_ids: list[str] | None) -> dict | None:
    """Totals and per-deployment locations for one species in *profile*'s store, matched on
    *sci_names* (a canonical name and its synonyms), within *scope_ids*; None when the store
    has none in scope. The deep copy keeps a caller's edit out of the lru_cache entry."""
    if not sci_names:
        return None
    scope_key = tuple(scope_ids) if scope_ids is not None else None
    return copy.deepcopy(_species_detail_by_sci_cached(
        profile, tuple(sci_names), scope_key, store_stamp((profile,))))


@lru_cache(maxsize=256)
def _species_detail_by_sci_cached(profile: str, sci_names: tuple[str, ...],
                                  scope_key: tuple[str, ...] | None,
                                  stamp: tuple) -> dict | None:
    scope_ids = list(scope_key) if scope_key is not None else None
    params: list = list(sci_names)
    placeholders = ",".join("?" * len(sci_names))
    base = f"FROM detections WHERE scientific_name IN ({placeholders})"
    base += _scope_clause(scope_ids, params)
    with connect(profile) as con:
        head = con.execute(
            f"SELECT MAX(common_name) AS common_name, COUNT(DISTINCT {_WINDOW_SQL}) AS total, "
            f"MAX(detection_datetime) AS last_obs {base}", params).fetchone()
        if not head or head["total"] == 0:
            return None
        locs = con.execute(
            f"SELECT deployment_id, site, location, COUNT(DISTINCT {_WINDOW_SQL}) AS n, "
            f"MAX(detection_datetime) AS last_obs {base} "
            "GROUP BY deployment_id ORDER BY n DESC", params).fetchall()
    return {
        "common_name": head["common_name"],
        "total": head["total"],
        "last_obs": head["last_obs"],
        "locations": [dict(r) for r in locs],
    }


# --- Clip candidate selection --------------------------------------------------
def space_candidates(rows: list[dict], n: int, gap_s: float) -> list[dict]:
    """The best *n* of *rows* (ordered best-first), spread out in time so one burst of
    activity cannot supply them all: a pick must be *gap_s* from every earlier pick at
    the same deployment. Rows that cannot be spaced are deferred, then backfilled in
    priority order if spacing alone yields fewer than *n*."""
    from datetime import datetime

    def _dt(s):
        try:
            return datetime.fromisoformat(s) if s else None
        except ValueError:
            return None

    chosen: list[dict] = []
    # deployment_id -> accepted datetimes; rows with no deployment_id share one bucket
    picked_times: dict[str | None, list] = {}
    deferred: list[dict] = []
    for r in rows:
        if len(chosen) >= n:
            break
        dt = _dt(r.get("detection_datetime"))
        dep = r.get("deployment_id")
        if dt is None:
            deferred.append(r)
        elif all(abs((dt - t).total_seconds()) >= gap_s
                 for t in picked_times.get(dep, [])):
            chosen.append(r)
            picked_times.setdefault(dep, []).append(dt)
        else:
            deferred.append(r)
    for r in deferred:
        if len(chosen) >= n:
            break
        chosen.append(r)
    return chosen[:n]


def clip_candidates(profile: str, scientific_name: str, scope_ids: list[str] | None,
                    rule: str = "top", n: int = settings.DEFAULT_TOP_N) -> list[dict]:
    """Up to *n* detections of a species to cut clips from, from one detector store,
    matched on the canonical scientific name and its synonyms. *rule* is 'top' or
    'bottom', a confidence-ordered pool, thinned."""
    names = synonyms_of(scientific_name)
    params: list = list(names)
    cols = ("SELECT deployment_id, site, location, file, start_s, end_s, "
            "confidence, scientific_name, detection_datetime, lat, lon "
            "FROM detections WHERE scientific_name IN (%s)" % ",".join("?" * len(names)))
    sql = cols + _scope_clause(scope_ids, params)
    if rule in ("top", "bottom"):
        order = "DESC" if rule == "top" else "ASC"
        sql += f" ORDER BY confidence {order}, file, start_s LIMIT ?"
        params.append(settings.CLIP_POOL_N)
        with connect(profile) as con:
            pool = [dict(r) for r in con.execute(sql, params)]
        pool = one_per_window(pool)
        pool.sort(key=lambda r: (-r["confidence"] if order == "DESC" else r["confidence"],
                                 r["file"], r["start_s"]))
        return space_candidates(pool, n, settings.CLIP_MIN_GAP_MIN * 60)
    raise ValueError(f"unknown rule {rule!r}")


def clip_sort_key(c: dict) -> tuple:
    """Browse order for a pooled clip: datetime, deployment, file, start, detector. Also
    the pagination cursor, so it must stay total and deterministic."""
    return (c.get("detection_datetime") or "", c["deployment_id"], c["file"],
            c["start_s"], c["detector"])


def all_clip_candidates(detectors: list[str], scientific_name: str,
                        scope_ids: list[str] | None) -> list[dict]:
    """Every detection window of *scientific_name* across the detectors' stores, within
    *scope_ids*, in clip_sort_key() order. The list is the lru_cache entry itself, no copy
    made: a caller copies a row before writing to it."""
    scope_key = tuple(scope_ids) if scope_ids is not None else None
    return _all_clip_candidates_cached(tuple(detectors), scientific_name, scope_key,
                                       store_stamp(tuple(detectors)))


@lru_cache(maxsize=16)
def _all_clip_candidates_cached(detectors: tuple[str, ...], scientific_name: str,
                                scope_key: tuple[str, ...] | None,
                                stamp: tuple) -> list[dict]:
    scope_ids = list(scope_key) if scope_key is not None else None
    names = synonyms_of(scientific_name)
    cols = ("SELECT deployment_id, site, location, file, start_s, end_s, "
            "confidence, scientific_name, detection_datetime, lat, lon "
            "FROM detections WHERE scientific_name IN (%s)" % ",".join("?" * len(names)))
    pool: list[dict] = []
    for prof in detectors:
        params: list = list(names)
        sql = cols + _scope_clause(scope_ids, params)
        try:
            with connect(prof) as con:
                rows = [dict(r) for r in con.execute(sql, params)]
        except FileNotFoundError:
            continue                       # a class detector with no store on disk
        for d in one_per_window(rows):
            d["detector"] = prof
            pool.append(d)
    pool.sort(key=clip_sort_key)
    return pool


def _co_display_name(canon_sci: str, row) -> str:
    """Display label for a co-species or cross-grid row: the store's common name, unless
    the synonym table remapped the row's scientific name, then display_name_for's."""
    remapped = row["scientific_name"] != canon_sci
    return display_name_for(canon_sci, None if remapped else row["common_name"])


def same_window_co_species(profile: str, deployment_id: str, file: str,
                           start_s: float, end_s: float, cons=None) -> list[dict]:
    """The species that the stores on this clip's grid detected at the same analysis window,
    the clip's own included, each tagged with its `source_profile`. A profile missing from
    *cons* (profile to open read connection) is opened here."""
    cons = cons or {}
    lo, hi = start_s - 0.01, start_s + 0.01
    out: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for prof in settings.grid_group_for(profile):
        try:
            with _read_on(prof, cons.get(prof)) as con:
                rows = con.execute(
                    "SELECT DISTINCT common_name, scientific_name, confidence, "
                    "start_s, end_s FROM detections WHERE deployment_id = ? AND file = ? "
                    "AND start_s BETWEEN ? AND ? ORDER BY confidence DESC",
                    [deployment_id, file, lo, hi])
                for r in rows:
                    sci = canonical_sci(r["scientific_name"])
                    if (prof, sci) in seen:
                        continue
                    seen.add((prof, sci))
                    out.append({"source_profile": prof,
                                "common_name": r["common_name"],
                                "scientific_name": sci,
                                "display_name": _co_display_name(sci, r),
                                "cls": class_of(sci),
                                "confidence": r["confidence"],
                                "start_s": r["start_s"], "end_s": r["end_s"]})
        except FileNotFoundError:
            # a missing store for a grid sibling contributes nothing
            continue
    return out


def cross_grid_overlaps(profile: str, deployment_id: str, file: str,
                        start_s: float, end_s: float, cons=None) -> list[dict]:
    """Detections from the other grid groups whose window overlaps this clip's window.
    `fully_contained` marks one that lies inside the played audio (the window plus
    CLIP_PAD_S each side, as clips_cache.extract_clip() cuts it). *cons* as above."""
    cons = cons or {}
    eps = 1e-6
    # played audio span [a_start, a_end], matching clips_cache.extract_clip's ss/dur
    pad = settings.CLIP_PAD_S
    a_start = max(0.0, start_s - pad)
    a_end = a_start + (end_s - start_s) + 2 * pad
    out: list[dict] = []
    for prof in settings.cross_grid_profiles(profile):
        try:
            with _read_on(prof, cons.get(prof)) as con:
                rows = con.execute(
                    "SELECT DISTINCT common_name, scientific_name, confidence, "
                    "start_s, end_s FROM detections WHERE deployment_id = ? AND file = ? "
                    "AND start_s < ? AND end_s > ? ORDER BY confidence DESC",
                    [deployment_id, file, end_s, start_s])
                for r in rows:
                    o_start, o_end = r["start_s"], r["end_s"]
                    contained = (o_start >= a_start - eps) and (o_end <= a_end + eps)
                    sci = canonical_sci(r["scientific_name"])
                    out.append({"source_profile": prof,
                                "common_name": r["common_name"],
                                "scientific_name": sci,
                                "display_name": _co_display_name(sci, r),
                                "cls": class_of(sci),
                                "confidence": r["confidence"],
                                "start_s": o_start, "end_s": o_end,
                                "fully_contained": contained})
        except FileNotFoundError:
            continue
    return out


def assign_cross_grid_windows(rows: list[dict]) -> list[dict]:
    """Give each distinct cross-grid window in *rows* a `window_slot` and `window_label`
    in time order, and sort the rows by window start, then confidence. Mutates and returns
    *rows*."""
    wins = sorted({(r["start_s"], r["end_s"]) for r in rows})
    n = len(wins)
    if n <= 1:
        keys = [("", "")]
    elif n == 2:
        keys = [("L", "Left"), ("R", "Right")]
    elif n == 3:
        keys = [("L", "Left"), ("M", "Mid"), ("R", "Right")]
    else:
        keys = [(str(i + 1), f"W{i + 1}") for i in range(n)]
    label = {w: keys[i] for i, w in enumerate(wins)}
    for r in rows:
        r["window_slot"], r["window_label"] = label[(r["start_s"], r["end_s"])]
    rows.sort(key=lambda r: (r["start_s"], -r["confidence"]))
    return rows


# --- Species across a class's detector stores ------------------------------------
def _species_rows_by_sci(profile: str, scope_ids: list[str] | None) -> list[dict]:
    """Detection count, last observation and a common name per scientific name in one
    detector store."""
    params: list = []
    sql = ("SELECT scientific_name, MAX(common_name) AS common_name, "
           "COUNT(*) AS total, MAX(detection_datetime) AS last_obs "
           "FROM detections WHERE 1=1")
    sql += _scope_clause(scope_ids, params)
    sql += " GROUP BY scientific_name"
    with connect(profile) as con:
        return [dict(r) for r in con.execute(sql, params)]


def store_stamp(profiles: tuple[str, ...] | list[str]) -> tuple:
    """Cache-key component for a set of detector stores: (path, mtime_ns, size) per
    profile, so a cache keyed on it invalidates when a store is re-shipped or appears."""
    out = []
    for p in profiles:
        path = config.db_path(p)
        try:
            st = path.stat()
            out.append((str(path), st.st_mtime_ns, st.st_size))
        except OSError:
            out.append((str(path), None, None))
    return tuple(out)


def recording_dates() -> dict[str, list[str]]:
    """Each deployment's dates with a detection in any store, sorted, cached on the
    store stamps."""
    return dict(_recording_dates_cached(store_stamp(tuple(settings.PROFILES))))


@lru_cache(maxsize=4)
def _recording_dates_cached(stamp: tuple) -> dict[str, list[str]]:
    days: dict[str, set[str]] = {}
    for prof in settings.PROFILES:
        try:
            with connect(prof) as con:
                rows = con.execute(
                    "SELECT DISTINCT deployment_id, date FROM detections").fetchall()
        except FileNotFoundError:
            continue
        for r in rows:
            if r["date"]:
                days.setdefault(r["deployment_id"], set()).add(str(r["date"]))
    return {dep: sorted(v) for dep, v in days.items()}


def species_rows_for_class(cls: str, scope_ids: list[str] | None) -> list[dict]:
    """One row per species in a class across its detector stores, ordered by total desc.
    `total` is the max across detectors. Each call gets a deep copy to mutate."""
    scope_key = tuple(scope_ids) if scope_ids is not None else None
    stamp = store_stamp(tuple(settings.class_detectors(cls)))
    return copy.deepcopy(_species_rows_for_class_cached(cls, scope_key, stamp))


@lru_cache(maxsize=64)
def _species_rows_for_class_cached(cls: str, scope_key: tuple[str, ...] | None,
                                   stamp: tuple) -> list[dict]:
    scope_ids = list(scope_key) if scope_key is not None else None
    rows: dict[str, dict] = {}
    for prof in settings.class_detectors(cls):
        for r in _species_rows_by_sci(prof, scope_ids):
            raw_sci = r["scientific_name"]
            if multi_class(prof) and class_of(raw_sci) != cls:
                continue                       # slice a multi-class store to cls
            sci = canonical_sci(raw_sci)
            a = rows.get(sci)
            if a is None:
                a = rows[sci] = {"scientific_name": sci, "common_name": r["common_name"],
                                 "counts": {}, "last_obs": r["last_obs"],
                                 "_name_src": prof}
            if prof in a["counts"]:
                # The species is in this store under a second binomial. Summing the
                # per-name rows would count a window labelled under both twice.
                merged = species_detail_by_sci(prof, synonyms_of(sci), scope_ids)
                a["counts"][prof] = merged["total"] if merged else r["total"]
            else:
                a["counts"][prof] = r["total"]
            if a["_name_src"] == "perch" and prof != "perch" and r["common_name"]:
                a["common_name"] = r["common_name"]   # prefer a non-Perch name
                a["_name_src"] = prof
            if (r["last_obs"] or "") > (a["last_obs"] or ""):
                a["last_obs"] = r["last_obs"]
    out: list[dict] = []
    for a in rows.values():
        a.pop("_name_src", None)
        a["display_name"] = display_name_for(a["scientific_name"], a["common_name"])
        a["total"] = max(a["counts"].values()) if a["counts"] else 0
        out.append(a)
    out.sort(key=lambda r: (-r["total"], r["common_name"] or ""))
    return out


# Columns the distribution charts may GROUP BY. The name is interpolated into SQL, so
# only these are allowed.
_GROUPABLE = {"hour", "deployment_id", "date"}


def class_grouped_counts(cls: str, scope_ids: list[str] | None,
                         col: str) -> dict:
    """Counts per value of *col*, summed across the class's detector stores with the
    multi-class stores sliced to *cls*. A call caught by two detectors counts in both, as in
    the distribution charts."""
    if col not in _GROUPABLE:
        raise ValueError(f"non-groupable column {col!r}")
    from collections import defaultdict
    out: dict = defaultdict(int)
    for prof in settings.class_detectors(cls):
        params: list = []
        sql = f"SELECT {col} AS k, COUNT(*) AS n FROM detections WHERE 1=1"
        sql += _scope_clause(scope_ids, params)
        if multi_class(prof):
            names, exclude = class_filter(cls)
            if names:
                op = "NOT IN" if exclude else "IN"
                sql += f" AND scientific_name {op} (%s)" % ",".join("?" * len(names))
                params += names
            elif not exclude:          # an empty include list: nothing from this store
                continue
        sql += f" GROUP BY {col}"
        with connect(prof) as con:
            for r in con.execute(sql, params):
                out[r["k"]] += r["n"]
    return dict(out)


def classes_with_data() -> tuple[str, ...]:
    """The classes with at least one detection, in CLASSES order — the classes the tabs
    offer (app.py also keeps the current one)."""
    return _classes_with_data_cached(store_stamp(tuple(settings.PROFILES)))


@lru_cache(maxsize=4)
def _classes_with_data_cached(stamp: tuple) -> tuple[str, ...]:
    return tuple(c for c in settings.CLASSES
                 if any(class_grouped_counts(c, None, "hour").values()))


def species_detail_for_class(cls: str, common_name: str,
                             scope_ids: list[str] | None) -> dict | None:
    """Cross-store totals and per-deployment locations for one species in a class, or
    None if no detector in the class has it in scope. `counts` is per-detector, `total`
    the max, and locations merge on the max per deployment so a call two detectors caught
    is not counted twice. The URL common name is resolved to canonical name + synonyms."""
    sci = None
    for prof in settings.class_detectors(cls):
        s = scientific_for(prof, common_name)
        if s:
            sci = s
            break
    if sci is None:
        return None
    canon = canonical_sci(sci)
    names = synonyms_of(canon)
    counts: dict[str, int] = {}
    locs: dict[str, dict] = {}
    last_obs = ""
    # The URL's common name may be either label of a merged species. The page carries the
    # row's, which is the name the index links.
    row = next((r for r in species_rows_for_class(cls, scope_ids)
                if r["scientific_name"] == canon), None)
    disp_common = row["common_name"] if row else common_name
    for prof in settings.class_detectors(cls):
        if multi_class(prof) and class_of(canon) != cls:
            continue                           # slice a multi-class store to cls
        d = species_detail_by_sci(prof, names, scope_ids)
        if d is None:
            continue
        counts[prof] = d["total"]
        last_obs = max(last_obs, d["last_obs"] or "")
        for loc in d["locations"]:
            L = locs.get(loc["deployment_id"])
            if L is None:
                locs[loc["deployment_id"]] = dict(loc)
            else:
                L["n"] = max(L["n"], loc["n"])
                L["last_obs"] = max(L["last_obs"] or "", loc["last_obs"] or "")
    if not counts:
        return None
    return {"common_name": disp_common, "scientific_name": canon,
            "display_name": display_name_for(canon, disp_common),
            "total": max(counts.values()), "counts": counts, "last_obs": last_obs,
            "locations": sorted(locs.values(), key=lambda r: (-r["n"], r["deployment_id"]))}


def species_key_for(cls: str, name: str, scope_ids: list[str] | None) -> str | None:
    """The /species/{common_name} key for *name*, the common name of the
    species_rows_for_class row it resolves to. *name* may be a stored common name, a
    scientific name, a synonym or a display name."""
    rows = species_rows_for_class(cls, scope_ids)
    if any(name == r["common_name"] for r in rows):
        return name
    canon = canonical_sci(name)
    for prof in settings.class_detectors(cls):
        sci = scientific_for(prof, name)
        if sci:
            canon = canonical_sci(sci)
            break
    for r in rows:
        if canon == r["scientific_name"] or name == r["display_name"]:
            return r["common_name"]
    return None


def all_species() -> list[dict]:
    """Every species in any detector store, one per canonical scientific name with a
    'Display (Scientific)' label, sorted by label, for the species pickers (all classes).
    `common_name` is the store's name, the key /species/{common_name} resolves."""
    return _all_species_cached(store_stamp(tuple(settings.PROFILES)))


@lru_cache(maxsize=4)
def _all_species_cached(stamp: tuple) -> list[dict]:
    # canonical scientific_name -> (common_name, profile it came from). The first store's
    # name is kept, except that a non-Perch common name replaces one Perch supplied.
    seen: dict[str, tuple[str | None, str]] = {}
    for prof in settings.PROFILES:
        try:
            with connect(prof) as con:
                rows = con.execute(
                    "SELECT scientific_name, MAX(common_name) AS common_name "
                    "FROM detections WHERE scientific_name IS NOT NULL "
                    "GROUP BY scientific_name").fetchall()
        except FileNotFoundError:
            continue                     # store not present yet (e.g. perch pre-run)
        for r in rows:
            canon = canonical_sci(r["scientific_name"])
            have = seen.get(canon)
            if have is None or (have[1] == "perch" and prof != "perch" and r["common_name"]):
                seen[canon] = (r["common_name"], prof)
    out = []
    for sci, (common, prof) in seen.items():
        disp = display_name_for(sci, common)
        label = f"{disp} ({sci})" if disp and disp != sci else sci
        out.append({"scientific_name": sci, "label": label, "common_name": common,
                    "cls": settings.class_for_profile(prof) or class_of(sci)})
    out.sort(key=lambda d: d["label"].lower())
    return out


def deployments_in_store(profile: str) -> list[str]:
    """The deployment ids in the profile's detection store, sorted, as a new list each call."""
    return list(_deployments_in_store_cached(profile, store_stamp((profile,))))


@lru_cache(maxsize=16)
def _deployments_in_store_cached(profile: str, stamp: tuple) -> tuple[str, ...]:
    with connect(profile) as con:
        return tuple(r[0] for r in con.execute(
            "SELECT DISTINCT deployment_id FROM detections ORDER BY 1"))


# Indexes the webapp's queries rely on at large row counts, created by ensure_indexes().
# detstore.py builds every store with them (its _INDEXES must include these).
SCALING_INDEXES = {
    "idx_dep": "CREATE INDEX IF NOT EXISTS idx_dep ON detections(deployment_id)",
    "idx_sci": "CREATE INDEX IF NOT EXISTS idx_sci ON detections(scientific_name)",
    "idx_hour": "CREATE INDEX IF NOT EXISTS idx_hour ON detections(hour)",
    "idx_conf": "CREATE INDEX IF NOT EXISTS idx_conf ON detections(confidence)",
    "idx_sp_conf":
        "CREATE INDEX IF NOT EXISTS idx_sp_conf "
        "ON detections(common_name, confidence)",
    # per-clip window lookup: equality on deployment_id+file, range on start_s
    "idx_dep_file_start":
        "CREATE INDEX IF NOT EXISTS idx_dep_file_start "
        "ON detections(deployment_id, file, start_s)",
}


def ensure_indexes(profile: str) -> list[str]:
    """Create the scaling indexes in *profile*'s store if missing, returning the names.
    Opens its own writable connection."""
    stmts = SCALING_INDEXES
    path = config.db_path(profile)
    if not path.exists():
        # No store yet: a writable connect would create an empty file, so skip.
        return []
    con = sqlite3.connect(path)
    try:
        for s in stmts.values():
            con.execute(s)
        con.commit()
    except sqlite3.OperationalError as e:
        # On the NAS the store is a read-only mount, so CREATE fails; detstore.py ships
        # the indexes (its _INDEXES is the source of truth).
        log.warning("ensure_indexes(%s): skipping, store is not writable (%s)", profile, e)
        return []
    finally:
        con.close()
    return list(stmts)
