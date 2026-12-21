#!/usr/bin/env python
"""Ranking and selection of reference-recording candidates for a species.

rank_candidates() sorts on _quality_key(), a tuple in which a lower value is better in every
field. A Site is a deployment's (lat, lon), and the locality field is the distance band from a
candidate to the nearest one.

Also here: the deployment sites read from the detections stores, and select_diverse(), which
spreads the chosen clips across call type and recordist.
"""
from __future__ import annotations

import math
import sys
from collections.abc import Sequence
from pathlib import Path

# Adds the bushchorus root and scripts/ to sys.path for these imports when the module is
# loaded by file location.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import detstore
import references

_Q_RANK = {"A": 0, "B": 1, "C": 2, "D": 3, "E": 4}    # XC quality grade, A best


# Words in XC's free-text `type` that flag a vocalisation as atypical for the species.
# The trailing space in "odd " keeps "oddly" from matching.
_ATYPICAL = ("unusual", "atypical", "aberrant", "strange", "odd ",
             "imitation", "mimic", "mimicry")


def _type_rank(t: str) -> int:
    """Sort rank for an XC `type`: call, then song, then anything else, with an atypical
    recording one step below a typical one of the same type."""
    t = (t or "").lower()
    odd = 1 if any(w in t for w in _ATYPICAL) else 0
    if "call" in t:
        return 0 + odd
    if "song" in t:
        return 2 + odd
    return 9


def _playback_rank(c: dict) -> int:
    """1 when the recordist declared playback. A blank `playback` field ranks with a declared no."""
    return 1 if (c.get("playback") or "").lower() == "yes" else 0


# ── Locality: distance from a candidate to the nearest deployment site ──
Site = tuple[float, float]           # (lat, lon) of a deployment site

# Upper edges in km of the distance bands, nearest first. Bands keep two nearby
# recordings from being ordered on GPS noise.
LOCALITY_BANDS_KM = (150, 500, 1500)

# The middle band, for a recording with no usable coordinates. A missing location ranks
# below a near recording and above a distant one.
LOCALITY_UNKNOWN_BAND = 2            # index into the bands above (0 = nearest)


def deployment_sites(con) -> list[Site]:
    """Deployment sites in a detections store, one per distinct non-blank (lat, lon)."""
    rows = con.execute("SELECT DISTINCT lat, lon FROM detections "
                       "WHERE lat IS NOT NULL AND lat != '' "
                       "AND lon IS NOT NULL AND lon != ''").fetchall()
    return [(float(lat), float(lon)) for lat, lon in rows]


def sites_in_stores(paths) -> list[Site]:
    """Deployment sites across the detections stores at *paths*."""
    found: set[Site] = set()
    for path in paths:
        if Path(path).exists():
            con = detstore.connect_ro(path)
            try:
                found.update(deployment_sites(con))
            finally:
                con.close()
    return sorted(found)


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in kilometres on a spherical Earth."""
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def _locality_rank(c: dict, sites: Sequence[Site]) -> int:
    """Distance band of the recording's `lat`/`lon` from the nearest of *sites*, 0 nearest.
    Coordinates that are missing or fail to parse take LOCALITY_UNKNOWN_BAND, never the band
    of (0.0, 0.0). With no sites every recording takes LOCALITY_UNKNOWN_BAND."""
    if not sites:
        return LOCALITY_UNKNOWN_BAND
    try:
        lat, lon = float(c["lat"]), float(c["lon"])
    except (KeyError, TypeError, ValueError):
        return LOCALITY_UNKNOWN_BAND
    km = min(_haversine_km(lat, lon, *site) for site in sites)
    if math.isnan(km):
        return LOCALITY_UNKNOWN_BAND
    for i, edge in enumerate(LOCALITY_BANDS_KM):
        if km < edge:
            return i
    return len(LOCALITY_BANDS_KM)


def rank_candidates(cands: list[dict], sites: Sequence[Site] = ()) -> list[dict]:
    """Candidate recordings best first, on _quality_key. Ties keep their input order.
    Locality sits below every recording-quality term, so it separates only recordings
    that are otherwise equal."""
    return sorted(cands, key=lambda c: _quality_key(c, sites))


def _quality_key(c: dict, sites: Sequence[Site] = ()) -> tuple:
    """Sort key for rank_candidates, most significant term first."""
    return (_type_rank(c.get("type", "")),                   # call < song < other
            _Q_RANK.get(c.get("q", ""), 9),                  # grade A first, ungraded last
            len([a for a in (c.get("also") or []) if a]),    # fewer background species
            _playback_rank(c),                               # declared playback last
            not c.get("in_country", False),                  # in config.XC_COUNTRY first
            _locality_rank(c, sites),                        # nearer a site first
            c.get("length_s", 10 ** 6))                      # shorter, unknown length last


def select_diverse(cands: list[dict], want: int, seed: Sequence[dict] = ()) -> list[dict]:
    """Pick *want* recordings from the ranked *cands*, spread across call type and recordist.
    *seed* recordings, already chosen, count as used types and recordists without taking a
    slot. Three passes in rank order take a new type and a new recordist, then a new type
    or a new recordist, then any, so the result is short of *want* only when *cands* is."""
    if want <= 0 or not cands:
        return []
    chosen: list[dict] = []
    remaining = list(cands)
    used_types: set[str] = set()
    used_recordists: set[str | None] = set()

    # An empty `type` goes in one shared "(untyped)" bucket. As an empty set it would count
    # as a new type for every candidate.
    def types_of(c: dict) -> set[str]:
        return references.categorise(c.get("type", "")) or {"(untyped)"}

    for s in seed:
        used_types |= types_of(s)
        used_recordists.add(s.get("recordist"))

    passes = (
        lambda c: not (types_of(c) & used_types) and c.get("recordist") not in used_recordists,
        lambda c: not (types_of(c) & used_types) or c.get("recordist") not in used_recordists,
        lambda c: True,
    )
    for accepts in passes:
        i = 0
        while i < len(remaining) and len(chosen) < want:
            c = remaining[i]
            if accepts(c):
                chosen.append(remaining.pop(i))
                used_types |= types_of(c)
                used_recordists.add(c.get("recordist"))
            else:
                i += 1
        if len(chosen) >= want:
            break
    return chosen
