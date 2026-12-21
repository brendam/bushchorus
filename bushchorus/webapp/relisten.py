"""The blind re-listen: a verified clip served again in the Random mode with its verdict
hidden, so the reviewer's agreement with their own earlier verdict can be reported
(docs/precision-estimation.md §Checking the reviewer).

Two draws, by how the clip's first verdict was made: on its own clip (`own`) or on a row
under another species' clip (`row`). A clip becomes a candidate once the reviewer has
saved RELISTEN_GAP verdicts since its last verdict event, and only while its pool is
unfinished. The save goes through reviews.record_relisten(), which stores the blind verdict
as the reviewer's own and flags the history event. The page and the history drawer carry no
re-listen label and no agreement rate.
"""
from __future__ import annotations

import random
from bisect import bisect_right

from . import order, reviews, settings

KINDS = ("own", "row")
# One slot per this many clips served.
SLOT_EVERY = 20


def candidates(state: order.ClassState, sci: str,
               detectors: list[str]) -> dict[str, list[tuple]]:
    """The verified clips of the species' unfinished pools with at least RELISTEN_GAP of the
    reviewer's saves after their last verdict event, by kind. Each is (detector,
    deployment_id, file, start_ms). Saves on any species count."""
    events = reviews.verdict_event_summary(scientific_name=sci, profiles=detectors)
    ids = reviews.history_ids()
    out: dict[str, list[tuple]] = {k: [] for k in KINDS}
    idx = state.cf.frame.index
    for det in detectors:
        pool = state.pool(det, sci)
        if pool is None or pool.plan.finished:
            continue
        for pos, code in zip(pool.positions, pool.codes, strict=True):
            if code == 0:
                continue
            key = idx[pos]
            rkey = (det, str(key[2]), str(key[3]), int(key[4]))
            ev = events.get(rkey)
            if ev is None or len(ids) - bisect_right(ids, ev["last_id"]) < settings.RELISTEN_GAP:
                continue
            out[reviews.relisten_kind(ev["first_row_kind"])].append(rkey)
    return out


def choose(cands: dict[str, list[tuple]], n: int, seed: str) -> tuple | None:
    """The clip to re-listen on a page of *n*, or None. *seed* fixes the draw for one page
    state, so a reload shows the same page."""
    rng = random.Random(seed)
    pool = [(k, c) for k in KINDS for c in cands.get(k, ())]
    if not pool or rng.random() >= min(1.0, n / SLOT_EVERY):
        return None
    return rng.choice(pool)[1]


def slot_position(n: int, seed: str) -> int:
    """Where in a page of *n* the re-listen sits."""
    return random.Random(seed + "|slot").randrange(max(1, n))


def agreement(profiles: list[str], scientific_name: str | None = None,
              reviewer_id: str | None = None) -> dict[str, dict[str, int]]:
    """Re-listen agreement by kind: how many blind verdicts matched the stored one."""
    out = {k: {"agree": 0, "total": 0} for k in KINDS}
    for ev in reviews.relisten_events(profiles, scientific_name, reviewer_id):
        k = ev["kind"] if ev["kind"] in KINDS else "own"
        out[k]["total"] += 1
        out[k]["agree"] += int(ev["agree"])
    return out


def agreement_by_month(profiles: list[str]) -> list[dict]:
    """Every reviewer's re-listen agreement by kind and UTC month of the event, one row each."""
    acc: dict[tuple, dict] = {}
    for ev in reviews.relisten_events(profiles, every_reviewer=True):
        k = ev["kind"] if ev["kind"] in KINDS else "own"
        key = (ev["reviewer_id"], ev["changed_at"][:7], k)
        row = acc.setdefault(key, {"reviewer_id": key[0], "month": key[1], "kind": k,
                                   "agree": 0, "total": 0})
        row["total"] += 1
        row["agree"] += int(ev["agree"])
    return [acc[k] for k in sorted(acc)]
