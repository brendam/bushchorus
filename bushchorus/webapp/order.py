"""The preset random order each pool is reviewed in, and the precision estimate read from it
(docs/precision-estimation.md).

A pool is one detector's detections of one species. A pool is verified in window_u() order,
and its sample is the first Plan.total clips of that order. The run is the verified clips
from the start of the order. The run's rate estimates the unverified clips, and every other
verified clip counts at its own value.

Also holds the recording periods that label clips by period, each class's detections with
their numbers (class_frame(), cached) and ClassState, one reviewer's verdicts joined to
them for a request.
"""
from __future__ import annotations

import hashlib
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from functools import lru_cache
from typing import cast

import numpy as np
import pandas as pd

from . import db, reviews, sampling, settings

config = settings.config

# Width in seconds of the cell window_u() hashes a detection on. Windows whose centres fall
# in one cell share a number, whichever detector made them. A change renumbers every pool.
CELL_S = 3.0

# Verdict codes in the frame: 0 is unverified.
VCODE = {"accept": 1, "likely": 2, "uncertain": 3, "reject": 4}
# Which codes each precision line counts as correct.
LINES = {"lower": (1,), "point": (1, 2), "upper": (1, 2, 3)}

STAGES = ("pilot", "sample", "top-up", "census", "finished")


def window_u(salt: str, deployment_id: str, file: str, start_s: float,
             end_s: float) -> float:
    """A detection's place in the review order, a number in [0, 1) hashed on its cell."""
    cell = int(((float(start_s) + float(end_s)) / 2) // CELL_S)
    digest = hashlib.sha256(f"{salt}|{deployment_id}|{file}|{cell}".encode()).digest()
    return int.from_bytes(digest[:8], "big") / 2 ** 64


# --- The plan and the estimate, on one pool's codes in order ---------------------

@dataclass(frozen=True)
class Plan:
    """Where a pool stands under the two-stage rule. `total` is the order prefix the pool
    is verified over. `census` is true for any plan whose prefix is the whole pool, a
    finished one included."""
    size: int
    verified: int
    run: int
    pilot: int
    stage: str
    total: int
    more_needed: int

    @property
    def finished(self) -> bool:
        return self.stage == "finished"

    @property
    def census(self) -> bool:
        return self.total == self.size


@dataclass(frozen=True)
class Estimate:
    """A pool's precision on each line (LINES). The interval is on the point line only."""
    point: float
    ci_low: float
    ci_high: float
    lower: float
    upper: float
    run: int
    run_good: int
    verified: int
    verified_good: int
    unverified: int

    @property
    def half_width(self) -> float:
        return max(self.point - self.ci_low, self.ci_high - self.point)


def run_length(verified: np.ndarray) -> int:
    """The number of verified clips before the first unverified one in review order."""
    unverified = np.flatnonzero(~verified)
    return int(unverified[0]) if len(unverified) else len(verified)


def _good(codes: np.ndarray, line: str) -> np.ndarray:
    return np.isin(codes, LINES[line])


def planning_rate(k: int, n: int, level: float = 0.8) -> float:
    """The rate a sample size is planned at from *k* correct of *n*: one half when the
    Jeffreys interval at *level* contains it, else the interval's end nearer one half."""
    a, b = k + 0.5, n - k + 0.5
    tail = (1 - level) / 2
    lo, hi = sampling.beta_quantile(a, b, tail), sampling.beta_quantile(a, b, 1 - tail)
    if lo <= 0.5 <= hi:
        return 0.5
    return hi if hi < 0.5 else lo


def plan_total(k: int, n: int, size: int, margin: float, confidence: float) -> int:
    """The order prefix to verify from *k* correct of *n*: Cochran's size at the planning rate."""
    return max(n, sampling.review_target(size, confidence, margin, planning_rate(k, n)))


def estimate_pool(codes: np.ndarray, confidence: float) -> Estimate | None:
    """The precision estimate from one pool's codes in order, or None before the run
    has a clip."""
    size = len(codes)
    verified = codes != 0
    run = run_length(verified)
    if run == 0:
        return None
    unverified = size - int(verified.sum())
    lines = {}
    for line in LINES:
        good = _good(codes, line)
        k = int(good[:run].sum())
        known = int(good.sum())
        lines[line] = (known, k, (known + unverified * k / run) / size)
    known, k, point = lines["point"]
    a, b = k + 0.5, run - k + 0.5
    tail = (1 - confidence) / 2
    lo_x, hi_x = sampling.beta_binomial_quantiles(unverified, a, b, (tail, 1 - tail))
    return Estimate(point=point,
                    ci_low=min(point, (known + lo_x) / size),
                    ci_high=max(point, (known + hi_x) / size),
                    lower=lines["lower"][2], upper=lines["upper"][2],
                    run=run, run_good=k, verified=int(verified.sum()), verified_good=known,
                    unverified=unverified)


def plan_pool(codes: np.ndarray, pilot: int, margin: float, confidence: float) -> Plan:
    """The two-stage rule on one pool's codes in order: a pilot, a total from the pilot's
    rate, one top-up when the interval still misses the margin, then finished at any width.
    Every total is recomputed from the verdicts, so a cleared verdict can reopen a pool."""
    size = len(codes)
    verified = codes != 0
    n_verified = int(verified.sum())
    run = run_length(verified)
    p = min(pilot, size)

    def _plan(stage: str, total: int) -> Plan:
        if total >= size:
            total = size
            stage = "finished" if run == size else "census"
        return Plan(size=size, verified=n_verified, run=run, pilot=p, stage=stage,
                    total=total, more_needed=int((codes[:total] == 0).sum()))

    if size <= pilot:
        return _plan("census", size)
    if run < p:
        return _plan("pilot", p)
    good = _good(codes, "point")
    total1 = plan_total(int(good[:p].sum()), p, size, margin, confidence)
    if total1 >= size:
        return _plan("census", size)
    if run < total1:
        return _plan("sample", total1)
    est = estimate_pool(codes, confidence)
    assert est is not None                        # run >= p > 0
    if est.half_width <= margin:
        return _plan("finished", total1)
    total2 = plan_total(int(good[:total1].sum()), total1, size, margin, confidence)
    if run < total2:
        return _plan("top-up", total2)
    return _plan("finished", total2)


# --- Deployment periods ----------------------------------------------------------

def split_periods(dates: Iterable[date], gap_days: int) -> list[tuple[date, date]]:
    """Runs of recording dates, a new run after a gap of more than *gap_days*."""
    out: list[tuple[date, date]] = []
    for d in sorted(set(dates)):
        if out and (d - out[-1][1]).days <= gap_days:
            out[-1] = (out[-1][0], d)
        else:
            out.append((d, d))
    return out


def period_label(start: date, end: date) -> str:
    """A period as display text, the year shown once when both ends share it."""
    if start == end:
        return start.strftime("%-d %b %Y")
    if start.year != end.year:
        return f"{start.strftime('%-d %b %Y')}–{end.strftime('%-d %b %Y')}"
    return f"{start.strftime('%-d %b')}–{end.strftime('%-d %b %Y')}"


def _parse_date(s: str) -> date | None:
    try:
        return date.fromisoformat(str(s)[:10])
    except ValueError:
        return None


@lru_cache(maxsize=4)
def _periods_cached(stamp: tuple, gap_days: int) -> dict[str, list[tuple[date, date]]]:
    out = {}
    for dep, days in db.recording_dates().items():
        parsed = [d for d in (_parse_date(s) for s in days) if d is not None]
        out[dep] = split_periods(parsed, gap_days)
    return out


def deployment_periods(gap_days: int | None = None) -> dict[str, list[tuple[date, date]]]:
    """Each deployment's recording periods under the gap rule, from the stores' dates."""
    gap = settings.PERIOD_GAP_DAYS if gap_days is None else gap_days
    return _periods_cached(db.store_stamp(tuple(settings.PROFILES)), gap)


def period_of(dep: str, day: date | None,
              periods: dict[str, list[tuple[date, date]]]) -> tuple[date, date] | None:
    if day is None:
        return None
    for start, end in periods.get(dep, ()):
        if start - timedelta(days=0) <= day <= end:
            return (start, end)
    return None


# --- The class frame: every detection of a class with its number ------------------

_KEY_LEVELS = ("detector", "sci", "deployment_id", "file", "start_ms")


class ClassFrame:
    """A class's detections, one row per detector window after the synonym merge, sorted by
    pool then u. The index is _KEY_LEVELS. `pools` maps (detector, sci) to the row positions
    of that pool, in that order."""

    def __init__(self, frame: pd.DataFrame):
        self.frame = frame
        self.u = frame["u"].to_numpy()
        self.co = frame["co"].to_numpy()
        idx = frame.index
        self.detector = idx.get_level_values("detector").to_numpy()
        self.deployment = idx.get_level_values("deployment_id")
        self.pools: dict[tuple[str, str], np.ndarray] = {}
        if len(frame):
            groups = frame.groupby(level=["detector", "sci"], sort=False,
                                   observed=True).indices
            for k, v in groups.items():
                d, s = cast(tuple, k)
                self.pools[(str(d), str(s))] = np.asarray(v)
        self._period_labels: np.ndarray | None = None

    def period_labels(self) -> np.ndarray:
        """The location and recording-period label of each row, in frame row order, so a pool
        indexes it by position. Computed once per frame, so a period moved by another class's
        store shows only when this class's stores change too."""
        if self._period_labels is None:
            periods = deployment_periods()
            pairs = pd.MultiIndex.from_arrays(
                [np.asarray(self.deployment, dtype=object),
                 self.frame["date"].to_numpy(dtype=object)])
            codes, uniques = pairs.factorize()
            labels = []
            for dep, day in uniques:
                per = period_of(str(dep), _parse_date(day), periods)
                loc = db.humanise_location(str(dep))
                labels.append(f"{loc} {period_label(*per)}" if per else f"{loc} undated")
            self._period_labels = np.asarray(labels, dtype=object)[codes]
        return self._period_labels

    def positions(self, keys: Sequence[tuple]) -> np.ndarray:
        """Row positions of review keys with species, -1 where the frame has no row."""
        if not keys:
            return np.zeros(0, dtype=np.int64)
        target = pd.MultiIndex.from_tuples(list(keys), names=list(_KEY_LEVELS))
        return np.asarray(self.frame.index.get_indexer(target))


def _co_flags(df: pd.DataFrame, detectors: list[str]) -> np.ndarray:
    """Whether another detector of the class detects the row's species in an overlapping
    window of the same recording. The other detector's windows are taken at its widest, so
    a truncated final window can count as overlapping."""
    co = np.zeros(len(df), dtype=bool)
    if len(detectors) < 2 or df.empty:
        return co
    gid = df.groupby(["sci", "deployment_id", "file"], sort=False,
                     observed=True).ngroup().to_numpy(dtype=np.int64)
    big = 10 ** 10
    start = df["start_ms"].to_numpy(dtype=np.int64)
    end = df["end_ms"].to_numpy(dtype=np.int64)
    det = df["detector"].to_numpy()
    for other in detectors:
        o = det == other
        if not o.any():
            continue
        width = int((end[o] - start[o]).max())
        keys = np.sort(gid[o] * big + start[o])
        mine = ~o
        lo = np.searchsorted(keys, gid[mine] * big + (start[mine] - width), side="right")
        hi = np.searchsorted(keys, gid[mine] * big + end[mine], side="left")
        co[mine] |= hi > lo
    return co


def _profile_frame(prof: str, cls: str) -> pd.DataFrame:
    """One detector's detections for the class, canonical species, one row per window."""
    params: list = []
    sql = ("SELECT deployment_id, file, start_s, end_s, confidence, scientific_name, "
           "detection_datetime FROM detections WHERE 1=1")
    if prof == "perch":
        names, exclude = db.perch_class_filter(cls)
        if names:
            op = "NOT IN" if exclude else "IN"
            sql += f" AND scientific_name {op} (%s)" % ",".join("?" * len(names))
            params += names
        elif not exclude:
            return pd.DataFrame()
    with db.connect(prof) as con:
        df = pd.read_sql_query(sql, con, params=params)
    if df.empty:
        return df
    canon = {s: db.canonical_sci(s) for s in df["scientific_name"].unique()}
    df["sci"] = df["scientific_name"].map(canon)
    df["start_ms"] = (df["start_s"].astype(float) * 1000).round().astype(np.int64)
    df["end_ms"] = (df["end_s"].astype(float) * 1000).round().astype(np.int64)
    df = (df.sort_values("confidence", ascending=False)
            .drop_duplicates(["sci", "deployment_id", "file", "start_ms"]))
    df["detector"] = prof
    df["date"] = df["detection_datetime"].astype(str).str.slice(0, 10)
    return df[["detector", "sci", "deployment_id", "file", "start_ms", "end_ms", "date"]]


def _build_class_frame(cls: str, salt: str) -> ClassFrame:
    detectors = settings.class_detectors(cls)
    parts = []
    for prof in detectors:
        try:
            part = _profile_frame(prof, cls)
        except FileNotFoundError:
            continue
        if not part.empty:
            parts.append(part)
    if not parts:
        empty = pd.DataFrame({c: [] for c in (*_KEY_LEVELS, "u", "co", "date")})
        return ClassFrame(empty.set_index(list(_KEY_LEVELS)))
    df = pd.concat(parts, ignore_index=True)
    cell = ((df["start_ms"] + df["end_ms"]) // 2 // int(CELL_S * 1000)).to_numpy()
    cells = pd.DataFrame({"deployment_id": df["deployment_id"], "file": df["file"],
                          "cell": cell})
    uniq = cells.drop_duplicates()
    uniq_u = {(d, f, c): window_u(salt, d, f, c * CELL_S, c * CELL_S)
              for d, f, c in uniq.itertuples(index=False)}
    df["u"] = [uniq_u[k] for k in cells.itertuples(index=False, name=None)]
    df["co"] = _co_flags(df, detectors)
    df = df.sort_values(["detector", "sci", "u", "deployment_id", "file", "start_ms"],
                        kind="stable")
    for col in ("detector", "sci", "deployment_id", "file", "date"):
        df[col] = df[col].astype("category")
    df = df.drop(columns=["end_ms"]).set_index(list(_KEY_LEVELS))
    return ClassFrame(df)


@lru_cache(maxsize=8)
def _class_frame_cached(cls: str, stamp: tuple, salt: str) -> ClassFrame:
    return _build_class_frame(cls, salt)


def class_frame(cls: str) -> ClassFrame:
    """The class's ClassFrame, cached on the store stamps and the order salt."""
    stamp = db.store_stamp(tuple(settings.class_detectors(cls)))
    return _class_frame_cached(cls, stamp, reviews.order_salt())


# --- One reviewer's state over a class -----------------------------------------

class PoolState:
    """One pool in the scope: its rows in order, their verdict codes and plan."""

    def __init__(self, cf: ClassFrame, detector: str, sci: str, positions: np.ndarray,
                 codes: np.ndarray):
        self.cf = cf
        self.detector = detector
        self.sci = sci
        self.positions = positions
        self.codes = codes
        self.u = cf.u[positions]
        self.plan = plan_pool(codes, settings.REVIEW_PILOT, settings.REVIEW_MARGIN,
                              settings.REVIEW_CONFIDENCE)
        self._estimate: Estimate | None = None
        self._estimated = False

    @property
    def size(self) -> int:
        return len(self.positions)

    @property
    def estimate(self) -> Estimate | None:
        if not self._estimated:
            self._estimate = estimate_pool(self.codes, settings.REVIEW_CONFIDENCE)
            self._estimated = True
        return self._estimate

    @property
    def threshold_u(self) -> float:
        """The number of the last clip in the plan's prefix, -1 when the prefix is empty."""
        return float(self.u[self.plan.total - 1]) if self.plan.total else -1.0

    def in_sample(self, u: float) -> bool:
        """Whether the clip numbered *u* is in the plan's prefix."""
        return u <= self.threshold_u

    def counts(self) -> dict[str, int]:
        return {v: int((self.codes == c).sum()) for v, c in VCODE.items()}

    def strata_rates(self) -> dict[str, tuple[int, int]]:
        """(correct, verified) over the verified clips, split by whether another detector
        agrees (`co`), on the point line. Every verified clip counts, in or out of the run."""
        co = self.cf.co[self.positions]
        verified = self.codes != 0
        good = _good(self.codes, "point")
        return {"co": (int((good & co).sum()), int((verified & co).sum())),
                "alone": (int((good & ~co).sum()), int((verified & ~co).sum()))}

    def domain_estimates(self, labels: Iterable) -> list[dict]:
        """Per-domain precision estimates from the same sample, largest domain first: verified
        clips at their value, the run's clips in the domain for its unverified rest. `point` is
        None until the run has a clip there."""
        labs = np.asarray(labels, dtype=object)
        run = self.plan.run
        verified = self.codes != 0
        good = _good(self.codes, "point")
        in_run = np.arange(len(self.codes)) < run
        out = []
        for lab in dict.fromkeys(labs.tolist()):
            m = labs == lab
            size = int(m.sum())
            n_j = int((verified & m).sum())
            n_run = int((in_run & m).sum())
            k_run = int((in_run & m & good).sum())
            known_good = int((good & m).sum())
            point = None
            if n_run:
                point = (known_good + (size - n_j) * k_run / n_run) / size
            out.append({"label": lab, "size": size, "verified": n_j, "run": n_run,
                        "point": point})
        out.sort(key=lambda d: -d["size"])
        return out

    def deployment_labels(self) -> np.ndarray:
        return np.asarray(self.cf.deployment[self.positions], dtype=object)

    def period_labels(self) -> np.ndarray:
        """Each clip's deployment period label under the gap rule."""
        return self.cf.period_labels()[self.positions]


class ClassState:
    """One reviewer's verdicts joined to a class's frame for the scope."""

    def __init__(self, cls: str, scope_ids: list[str] | None,
                 reviewer_id: str | None = None):
        self.cls = cls
        self.scope_ids = scope_ids
        self.cf = class_frame(cls)
        n = len(self.cf.frame)
        self.codes = np.zeros(n, dtype=np.int8)
        rows = reviews.verdicts_for_profiles(settings.class_detectors(cls), reviewer_id)
        if rows:
            keys = [(r["profile"], db.canonical_sci(r["scientific_name"]), r["deployment_id"],
                     r["file"], r["start_ms"]) for r in rows]
            pos = self.cf.positions(keys)
            ok = pos >= 0
            self.codes[pos[ok]] = np.array([VCODE[r["verdict"]] for r in rows],
                                           dtype=np.int8)[ok]
        if scope_ids is None:
            self.in_scope = np.ones(n, dtype=bool)
        else:
            self.in_scope = np.asarray(self.cf.deployment.isin(scope_ids))
        self._pools: dict[tuple[str, str], PoolState | None] = {}

    def pool(self, detector: str, sci: str) -> PoolState | None:
        """The pool's state, or None when the detector has no detection of the species
        in scope."""
        key = (detector, sci)
        if key not in self._pools:
            positions = self.cf.pools.get(key)
            if positions is not None:
                positions = positions[self.in_scope[positions]]
            if positions is None or not len(positions):
                self._pools[key] = None
            else:
                self._pools[key] = PoolState(self.cf, detector, sci, positions,
                                             self.codes[positions])
        return self._pools[key]

    def pools(self) -> list[PoolState]:
        """Every non-empty pool in scope."""
        out = []
        for det, sci in self.cf.pools:
            p = self.pool(det, sci)
            if p is not None:
                out.append(p)
        return out

    def next_clips(self, sci: str, detectors: list[str], n: int) -> list[tuple]:
        """The next *n* unverified clips of the species across *detectors*, by number over
        the whole order: a finished pool keeps serving past its planned total. A tie serves
        the longer window first. Each is (detector, deployment_id, file, start_ms)."""
        cands = []
        for det in detectors:
            p = self.pool(det, sci)
            if p is None:
                continue
            width = -(settings.window_s(det) or 0.0)
            for pos, u, code in zip(p.positions, p.u, p.codes, strict=True):
                if code == 0:
                    cands.append((u, width, det, int(pos)))
        cands.sort()
        idx = self.cf.frame.index
        out = []
        for _u, _w, det, pos in cands[:n]:
            key = idx[pos]
            out.append((det, str(key[2]), str(key[3]), int(key[4])))
        return out

    def in_sample(self, detector: str, sci: str, deployment_id: str, file: str,
                  start_ms: int) -> bool | None:
        """Whether the detection is in its pool's plan prefix. None when the pool or the
        detection is out of scope, or the frame has no such row."""
        return self.in_sample_many([(detector, sci, deployment_id, file, start_ms)])[0]

    def in_sample_many(self, keys: Sequence[tuple]) -> list[bool | None]:
        """Whether each (detector, sci, deployment_id, file, start_ms) key is in its pool's plan
        prefix, in key order; None where the key has no pool, no frame row or a row out of
        scope."""
        positions = self.cf.positions(keys)
        out: list[bool | None] = []
        for key, pos in zip(keys, positions, strict=True):
            p = self.pool(key[0], key[1])
            if p is None or pos < 0 or not self.in_scope[pos]:
                out.append(None)
            else:
                out.append(p.in_sample(float(self.cf.u[pos])))
        return out
