#!/usr/bin/env python
"""Reference-call auditioning for step06_reference_calls.py: download a pool of candidate
recordings for a species, score each with a detector, and prefer the ones it heard. The
metadata ranking cannot tell whether the species is audible in a recording.

Every audition appends to a CSV score log (AUDITION_FIELDS), one row per candidate per
detector, a failed download included.

Also holds the detector choice per class (detector_for_taxon, classifiers_for_audition)
and the species_class.csv loader.
"""
from __future__ import annotations

import csv
import datetime as _dt
import sys
import time
from collections.abc import Sequence
from pathlib import Path

# Adds the bushchorus root and scripts/ to sys.path for these imports when the module is
# loaded by file location.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import config
import netfetch
import reference_scoring
import xc_api
from reference_ranking import select_diverse
from reference_verdicts import split_pinned

# The confidence a candidate needs to count as heard by BirdNET or VicFrogNET.
AUDITION_MIN_CONF = 0.5

# The heard floor when Perch is the only detector asked, the perch profile's store_min_conf.
# Perch scores a mammal above 0.5 on most bird recordings, so a lower floor screens nothing.
PERCH_AUDITION_MIN_CONF = 0.999


def audition_floor(classifiers) -> float:
    """The heard floor for *classifiers*, Perch's own only when every detector asked is Perch."""
    clfs = tuple(classifiers)
    return (PERCH_AUDITION_MIN_CONF
            if clfs and all(c == reference_scoring.PERCH for c in clfs) else AUDITION_MIN_CONF)


def choose_audited(cands: list[dict], scores: dict[str, float], want: int,
                   pins: Sequence[tuple[str, str]] = (),
                   min_conf: float = AUDITION_MIN_CONF) -> list[dict]:
    """Pick *want* of *cands*: pinned ones first, then those scoring *min_conf* or more,
    then unheard ones to fill the quota. *cands* is metadata-ranked, best first. A pin
    takes its slot whatever its score."""
    pinned, _absent = split_pinned(cands, list(pins))
    pinned = pinned[:want]
    pin_ids = {c["id"] for c in pinned}
    cands = [c for c in cands if c["id"] not in pin_ids]
    want -= len(pinned)
    if want <= 0:
        return pinned
    heard = [c for c in cands if scores.get(c["id"], 0.0) >= min_conf]
    if len(heard) >= want:
        # Enough candidates were heard, so select_diverse spreads the picks across call type
        # and recordist.
        return pinned + select_diverse(heard, want, seed=pinned)
    heard_ids = {c["id"] for c in heard}
    rest = [c for c in cands if c["id"] not in heard_ids]
    return pinned + heard + select_diverse(rest, want - len(heard), seed=pinned + heard)


# The audition score log, one row appended per candidate per detector.
AUDITION_LOG_NAME = "audition_scores.csv"
AUDITION_FIELDS = ["fetched_at", "profile", "scientific_name", "search_name", "source",
                   "id", "rank", "detector", "score", "floor", "heard", "pinned",
                   "chosen", "download"]


def _yn(b: bool) -> str:
    return "yes" if b else "no"     # yes/no, as audio_validate's check log writes it


def append_audition_rows(log_path: Path, rows: list[dict]) -> None:
    """Append *rows* to the audition CSV, with a header when the file is missing or empty."""
    if not rows:
        return
    log_path = Path(log_path)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    new = not log_path.exists() or log_path.stat().st_size == 0
    with log_path.open("a", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=AUDITION_FIELDS)
        if new:
            w.writeheader()
        w.writerows(rows)


def audition(pool_dir: Path, scientific_name: str, cands: list[dict], want: int,
             classifiers: list, pins: Sequence[tuple[str, str]] = (),
             scores_log: Path | None = None, profile: str = "",
             search_name: str = "") -> list[dict]:
    """Download *cands* into *pool_dir*, score each for *scientific_name* with every
    classifier, and return the *want* that choose_audited picks.

    With *scores_log* set, every candidate gets a log row, including one whose download failed."""
    staged: list[tuple[dict, Path]] = []
    ranks = {c["id"]: i for i, c in enumerate(cands, 1)}   # metadata rank, 1-based
    failed: dict[str, str] = {}              # id -> why it never reached a detector
    for c in cands:
        url = c.get("audio_url")
        if not url:
            failed[c["id"]] = "no audio_url"
            continue
        ext = (url.split("?")[0].rsplit(".", 1)[-1] or "mp3").lower()
        if ext not in ("mp3", "wav", "m4a", "ogg", "flac"):
            ext = "mp3"
        p = pool_dir / f"{c['source']}{c['id']}.{ext}"
        try:
            netfetch.download_file(url, p, headers=xc_api.UA, max_mb=25)
        except Exception as e:
            print(f"     (audition {c['id']} download failed: {e})")
            failed[c["id"]] = f"failed: {e}"
            continue
        if p.exists():
            staged.append((c, p))
        time.sleep(1.0)                      # rate-limit requests to the source
    # A staged file can disappear after its download returns. It is logged apart from a
    # failed download.
    for c, p in staged:
        if not p.exists():
            failed[c["id"]] = "vanished after download"
    staged = [(c, p) for c, p in staged if p.exists()]
    floor = audition_floor(classifiers)
    if not staged:
        # The pool is logged even when no candidate arrived.
        _log_audition(scores_log, cands, staged, {}, {}, ranks, failed, floor,
                      set(), set(), scientific_name, profile, search_name)
        return []
    scores: dict[str, float] = {}
    per_detector: dict[tuple[str, str], float] = {}      # (id, detector) -> its own best
    for classifier in classifiers:
        label = reference_scoring.detector_label(classifier)
        rows = reference_scoring.score_targets(
            [(p, scientific_name) for _c, p in staged], classifier)
        for c, p in staged:
            best = max((r[2] for r in rows.get(p, []) if r[3] == scientific_name), default=0.0)
            per_detector[(c["id"], label)] = best
            scores[c["id"]] = max(scores.get(c["id"], 0.0), best)
    chosen = choose_audited([c for c, _p in staged], scores, want, pins=pins,
                            min_conf=floor)
    chosen_ids = {c["id"] for c in chosen}
    pin_ids = {str(rid) for _src, rid in pins}
    print("     audition: " + ", ".join(
        f"{c['id']}={scores.get(c['id'], 0.0):.2f}"
        + ("*" if c["id"] in chosen_ids else "") for c, _p in staged))
    _log_audition(scores_log, cands, staged, scores, per_detector, ranks, failed, floor,
                  chosen_ids, pin_ids, scientific_name, profile, search_name)
    for c, p in staged:                      # pool paths, which the caller copies
        c["_local"] = p
    return chosen


def _log_audition(scores_log: Path | None, cands: list[dict], staged: list, scores: dict,
                  per_detector: dict, ranks: dict, failed: dict, floor: float,
                  chosen_ids: set, pin_ids: set, scientific_name: str, profile: str,
                  search_name: str) -> None:
    """Build and append the audition rows. Every candidate in the pool appears — a
    downloaded one once per detector, a failed one once with its reason."""
    if scores_log is None:
        return
    stamp = _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")
    staged_ids = {c["id"] for c, _p in staged}
    detectors = sorted({d for _cid, d in per_detector})

    def base(c: dict) -> dict:
        return {"fetched_at": stamp, "profile": profile, "scientific_name": scientific_name,
                "search_name": search_name or scientific_name, "source": c.get("source", ""),
                "id": c["id"], "rank": ranks.get(c["id"], ""),
                "floor": f"{floor:g}",
                "pinned": _yn(str(c["id"]) in pin_ids),
                "chosen": _yn(c["id"] in chosen_ids)}

    rows: list[dict] = []
    for c in cands:
        if c["id"] in staged_ids:
            for d in detectors:
                row = base(c)
                score = per_detector.get((c["id"], d))
                row.update({"detector": d,
                            "score": "" if score is None else f"{score:.4f}",
                            # `heard` uses the best score across detectors, so a row can pair
                            # a score under the floor with heard=yes.
                            "heard": _yn(scores.get(c["id"], 0.0) >= floor),
                            "download": "ok"})
                rows.append(row)
        else:
            row = base(c)
            row.update({"detector": "", "score": "", "heard": _yn(False),
                        "chosen": _yn(False),
                        "download": failed.get(c["id"], "not attempted")})
            rows.append(row)
    append_audition_rows(scores_log, rows)


def classifiers_for_audition() -> list:
    """BirdNET and the frogs profile's classifier (VicFrogNET), the detectors asked for a
    species with no class in species_class.csv. Neither hears a mammal."""
    classifiers = [None]                                   # None is the built-in BirdNET model
    frog_clf = config.PROFILES.get("frogs", {}).get("classifier")
    if frog_clf and frog_clf != reference_scoring.PERCH:
        classifiers.append(frog_clf)                        # VicFrogNET (frogs)
    return classifiers


def detector_for_taxon(species_class: dict[str, str], classifiers: list):
    """A function from scientific name to the classifier list for its class in
    *species_class*, one detector per class. It returns None for a species with no class,
    and for a frog when *classifiers* holds no frog classifier."""
    frog_clf = next((c for c in classifiers if c and c != reference_scoring.PERCH), None)
    per_class = {"bird": [None],
                 "frog": [frog_clf] if frog_clf else None,
                 "mammal": [reference_scoring.PERCH],
                 "other": [reference_scoring.PERCH]}

    def pick(scientific_name: str) -> list | None:
        return per_class.get(species_class.get(scientific_name) or "")

    return pick


def load_species_class(path: Path) -> dict[str, str]:
    """Scientific name to class (bird, frog, mammal or other) from species_class.csv,
    or {} when the file is missing."""
    if not path.exists():
        return {}
    with path.open(newline="", encoding="utf-8") as fh:
        return {(r.get("scientific_name") or "").strip(): (r.get("class") or "").strip()
                for r in csv.DictReader(fh)}
