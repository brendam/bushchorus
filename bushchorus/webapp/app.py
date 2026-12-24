"""
app.py — the review web app: Jinja2 pages and JSON and audio endpoints (FastAPI).

Handlers are sync `def`, so FastAPI runs their blocking SQLite and ffmpeg work in its
threadpool (docs/review-app-user.md §Architecture). Each request runs as the reviewer the
reviewer_identity middleware sets in reviews.CURRENT_REVIEWER. Verdicts and
reviewer-added rows are written to reviews.sqlite. The detection stores are only read.

Run from the pipeline directory: uvicorn webapp.app:app --reload --port 8000
"""
from __future__ import annotations

import base64
import glob
import json
import logging
import os
import sqlite3
import threading
from contextlib import ExitStack, asynccontextmanager
from datetime import datetime
from pathlib import Path

from fastapi import Depends, FastAPI, Form, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

from . import (
    activity,
    charts,
    clips_cache,
    db,
    identity,
    order,
    precision_report,
    relisten,
    reviews,
    settings,
    storage,
    sun,
)
from .version import app_version

config = settings.config
import references  # noqa: E402

HERE = Path(__file__).resolve().parent
log = logging.getLogger(__name__)


def warm_caches() -> None:
    """Fill the index chart caches for every class at the default scope. index_charts()
    also fills db.species_rows_for_class()'s cache."""
    scope_ids = settings.scope_deployment_ids(settings.DEFAULT_SCOPE)
    for cls in db.classes_with_data():
        charts.index_charts(cls, scope_ids)
        charts.index_events(cls, scope_ids)


def _warm_caches_background() -> None:
    try:
        warm_caches()
    except Exception:                          # the caches then fill on first request
        log.exception("cache pre-warm failed (pages will just warm lazily)")


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings.ensure_dirs()
    reviews.init_db()
    identity.check_configured_reviewer()
    for p in settings.PROFILES:
        try:
            db.ensure_indexes(p)
        except FileNotFoundError:
            pass
    # The cache pre-warm runs on a daemon thread, and startup and /healthz do not wait for it.
    # BUSHCHORUS_PREWARM=0 turns it off, as the test suite does.
    if os.environ.get("BUSHCHORUS_PREWARM", "1") != "0":
        threading.Thread(target=_warm_caches_background,
                         name="aggregate-cache-prewarm", daemon=True).start()
    yield


app = FastAPI(title="Bush Chorus", lifespan=lifespan)


@app.exception_handler(identity.IdentityError)
async def identity_error(request: Request, exc: identity.IdentityError):
    return JSONResponse({"error": str(exc)}, status_code=exc.status)


@app.middleware("http")
async def reviewer_identity(request: Request, call_next):
    """Resolve the request's reviewer (identity.resolve) into reviews.CURRENT_REVIEWER, the
    ContextVar the threadpool handlers read. A bad or unknown Access token is answered here."""
    try:
        who = await run_in_threadpool(identity.resolve, request.headers)
    except identity.IdentityError as e:
        return JSONResponse({"error": str(e)}, status_code=e.status)
    token = reviews.CURRENT_REVIEWER.set(who)
    # Record the reviewer's last request for /api/activity.
    activity.touch(who.reviewer_id, who.display_name, request.url.path, request.method)
    try:
        response = await call_next(request)
    finally:
        reviews.CURRENT_REVIEWER.reset(token)
    # A page is fetched on every visit. Its ?v= stamps name the current static files.
    if response.headers.get("content-type", "").startswith("text/html"):
        response.headers["Cache-Control"] = "no-store"
    return response


app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
# The shipped templates first, then this installation's own under config.LOCAL, so a
# shipped name is never shadowed.
LOCAL_TEMPLATES = config.LOCAL / "webapp" / "templates"
templates = Jinja2Templates(directory=[HERE / "templates", LOCAL_TEMPLATES])
# The site's own reviewer traps; the help page lists them when the file exists.
SITE_TRAPS_TEMPLATE = LOCAL_TEMPLATES / "site" / "known-traps.html"
# Cache-busting token for same-origin static URLs (?v=): the short commit SHA and the newest
# static-file mtime, computed per render. Files under static/vendor/ are not stamped.
_ASSET_SHA = app_version().split()[0] if app_version() else "dev"


def _asset_v() -> str:
    try:
        m = max((p.stat().st_mtime for p in (HERE / "static").rglob("*") if p.is_file()),
                default=0.0)
    except OSError:
        m = 0.0
    return f"{_ASSET_SHA}-{int(m)}"


templates.env.globals["asset_v"] = _asset_v
# The shareable base for the per-clip copy-link (settings.PUBLIC_URL); read per
# render so a test can patch it.
templates.env.globals["public_url"] = lambda: settings.PUBLIC_URL

CLIP_N_OPTIONS = [3, 5, 10, 20]
# Cookie holding the reviewer's clips-per-page, set whenever the URL carries n=.
CLIP_N_COOKIE = "clip_n"
CLIP_N_MAX = 50

# Display name of the model behind each detector. reviews.HUMAN_PROFILE is the detector for
# species a reviewer adds. Its rows are in reviews.sqlite, and it has no detection store.
DETECTOR_LABELS = {"birds": "BirdNET 2.4", "birdnet3": "BirdNET 3.0", "frogs": "VicFrogNET",
                   "perch": "Perch", reviews.HUMAN_PROFILE: "Human"}


def _floor(profile: dict) -> float:
    """The lowest score a profile's detection store keeps."""
    store = profile.get("store_min_conf")
    return profile["min_conf"] if store is None else store


def detector_tooltips(profiles: dict) -> dict:
    """Tooltip on each detector badge; the floors come from *profiles* (config.PROFILES)."""
    tips = {
        "birds": f"BirdNET 2.4 — bird-call detector · score {_floor(profiles['birds']):g}–1.0",
        "frogs": f"VicFrogNET — Victorian frog-call detector · score "
                 f"{_floor(profiles['frogs']):g}–1.0",
        "perch": "Perch, Google's multi-taxa classifier. Its score is a presence threshold "
                 "rather than a confidence, so no percentage is shown.",
        reviews.HUMAN_PROFILE: "Human: a species a reviewer added while listening to this "
                               "window. The verdict carries the certainty.",
    }
    if "birdnet3" in profiles:
        tips["birdnet3"] = (f"BirdNET 3.0 — newer BirdNET model: birds, and also frogs, "
                            f"mammals and insects · score {_floor(profiles['birdnet3']):g}–1.0")
    return tips


DETECTOR_TOOLTIPS = detector_tooltips(config.PROFILES)

# Detectors whose score is shown as a % confidence.
CALIBRATED_PROFILES = {"birds", "birdnet3", "frogs"}

def detector_thresholds(profiles: dict) -> dict:
    """Window length and floor per detector, for the index page's thresholds panel. The floors
    come from *profiles* (config.PROFILES); the windows are config.GRID_GROUPS'."""
    text = {}
    for name in ("birds", "birdnet3", "frogs"):
        if name not in profiles:
            continue
        floor = _floor(profiles[name])
        text[name] = {"window": "3 s", "floor": f"keeps windows scoring ≥ {floor:.2f}",
                      "shown": f"shown as a {round(floor * 100)}–100% confidence"}
    store_floor = profiles["perch"]["store_min_conf"]
    text["perch"] = {"window": "5 s", "floor": f"presence only — keeps windows ≥ {store_floor:g}",
                     "shown": "uncalibrated, so no % is shown"}
    return text


DETECTOR_THRESHOLDS = detector_thresholds(config.PROFILES)

# Values of the species page's status= filter. "" is no filter, and "flagged" is the
# follow-up annotation whatever the verdict.
_REAL_VERDICTS = ("accept", "likely", "uncertain", "reject")
_STATUS_VALUES = ("", "not-reviewed", *_REAL_VERDICTS, "flagged")


def _normalise_status(status: str) -> str:
    """Canonical status filter from the request's `status=`: "all" and an unknown value
    mean no filter."""
    s = (status or "").strip().lower()
    if s == "all":
        return ""
    return s if s in _STATUS_VALUES else ""


def _encode_cursor(key: tuple) -> str:
    """URL-safe opaque cursor for a clip's stable sort key (db.clip_sort_key)."""
    raw = json.dumps(list(key), separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).decode()


def _parse_clip(clip: str) -> tuple[str, int] | None:
    """Parse a `<file>@<start_s>` clip address into (file, start_ms), or None when malformed."""
    file, sep, start = (clip or "").strip().rpartition("@")
    if not sep or not file:
        return None
    try:
        return file, reviews.start_ms(float(start))
    except ValueError:
        return None


def _decode_cursor(s: str) -> tuple | None:
    """Inverse of _encode_cursor; None if the cursor is missing or malformed."""
    if not s:
        return None
    try:
        return tuple(json.loads(base64.urlsafe_b64decode(s.encode()).decode()))
    except Exception:
        return None


# --- Shared context ------------------------------------------------------------
def _scope_options(cls: str) -> list[dict]:
    """Scope dropdown options: the current batch, all data, then each deployment id in the
    class's detector stores."""
    opts = [{"value": settings.SCOPE_BATCH, "label": "Current batch"},
            {"value": settings.SCOPE_ALL, "label": "All data"}]
    seen: set[str] = set()
    for prof in settings.class_detectors(cls):
        try:
            for dep_id in db.deployments_in_store(prof):
                if dep_id not in seen:
                    seen.add(dep_id)
                    opts.append({"value": dep_id, "label": dep_id})
        except FileNotFoundError:
            pass
    return opts


def _clip_n(request: Request, n: int | None) -> int:
    """Clips per page, from *n*, the CLIP_N_COOKIE value or the default. Only the cookie
    value is checked against CLIP_N_OPTIONS. An explicit *n* is taken as given."""
    if n is None:
        try:
            n = int(request.cookies.get(CLIP_N_COOKIE, ""))
        except (TypeError, ValueError):
            n = settings.DEFAULT_CLIP_N
        if n not in CLIP_N_OPTIONS:
            n = settings.DEFAULT_CLIP_N
    return max(1, min(n, CLIP_N_MAX))


def _owner_only() -> None:
    """Answers 403 unless the request is from the deployment's own reviewer. Routes
    that only the owner may use carry OWNER_ONLY."""
    if not identity.is_owner():
        raise HTTPException(403, "only the deployment's own reviewer may do this")


OWNER_ONLY = [Depends(_owner_only)]


def _base_ctx(request: Request, cls: str, scope: str, sort: str) -> dict:
    # The class tabs list the classes with detections, plus the current one. Every class
    # is listed when none has data.
    classes = list(db.classes_with_data()) or list(settings.CLASSES)
    if cls not in classes:
        classes.append(cls)
    return {
        "request": request,
        "cls": cls,
        "classes": classes,
        "class_labels": settings.CLASS_LABELS,
        "detector_labels": DETECTOR_LABELS,
        "detector_tooltips": DETECTOR_TOOLTIPS,
        "calibrated_profiles": CALIBRATED_PROFILES,
        "scope": scope,
        "scope_label": settings.scope_label(scope),
        "scope_options": _scope_options(cls),
        "sort": sort,
        "reviewer": reviews.current_reviewer(),
        "is_owner": identity.is_owner(),        # shows the Storage link in the header
    }


def _site_list() -> list[dict]:
    """Recording locations grouped by site and humanised, from every detection store
    whatever the class."""
    by_site: dict[str, set] = {}
    for prof in settings.PROFILES:
        try:
            for dep_id in db.deployments_in_store(prof):
                site = dep_id.split("/", 1)[0]
                by_site.setdefault(site, set()).add(dep_id)
        except FileNotFoundError:
            pass
    return [{"site": db.humanise_location(site),     # humanise_location also takes a bare site id
             "locations": sorted(db.humanise_location(d) for d in deps)}
            for site, deps in sorted(by_site.items())]


def _validate_profile(profile: str) -> str:
    # 'human' is a valid verdict/audio profile (reviewer-added rows) even though it
    # has no detection store — its clips are windows of the same recordings.
    if profile not in settings.PROFILES and profile != reviews.HUMAN_PROFILE:
        raise HTTPException(404, f"unknown profile {profile!r}")
    return profile


def _validate_class(cls: str) -> str:
    if cls not in settings.CLASSES:
        raise HTTPException(404, f"unknown class {cls!r}")
    return cls


def _clip_modes(cls: str, counts: dict | None = None) -> list[dict]:
    """The clip modes for a class's species page: top and bottom per detector, random, all,
    and a random:<detector> mode per detector for the draw-from list. A detector's modes
    are disabled when *counts* gives it no detections. None enables them all."""
    modes: list[dict] = []
    for prof in settings.class_detectors(cls):
        lbl = DETECTOR_LABELS.get(prof, prof)
        has = counts is None or counts.get(prof, 0) > 0
        modes.append({"key": f"top:{prof}", "label": f"Top {lbl}", "enabled": has,
                      "help": f"{lbl}'s highest-scoring clips first. A ranked list, so it "
                              "does not feed the precision estimate."})
        modes.append({"key": f"bottom:{prof}", "label": f"Lowest {lbl}", "enabled": has,
                      "help": f"{lbl}'s lowest-scoring clips first, where the doubtful "
                              "detections sit. A ranked list, so it does not feed the "
                              "precision estimate."})
    modes.append({"key": "random", "label": "Random", "enabled": True,
                  "help": "The next clips in the species' preset random order, the "
                          "mode that measures how often the detector is right. Give every "
                          "clip a verdict."})
    modes.append({"key": "all", "label": "All", "enabled": True,
                  "help": "Every clip in time order, with filters by verdict, flag, "
                          "comment and reviewer"})
    for prof in settings.class_detectors(cls):
        modes.append({"key": f"random:{prof}", "label": DETECTOR_LABELS.get(prof, prof),
                      "enabled": counts is None or counts.get(prof, 0) > 0,
                      "draw_from": prof})
    return modes


def _filter_by_review(pool: list[dict], status: str, q: str, *, scientific_name: str,
                      profiles: list[str], scope_ids: list[str] | None,
                      by: str = "") -> list[dict]:
    """The clips in *pool* that match the review filter: *status* (a verdict, `not-reviewed`
    or `flagged`) and *q* (remark text, `*` for any remark). *by* filters on another
    reviewer's rows."""
    if not (status or q):
        return pool
    vmap = reviews.reviewed_verdicts(scientific_name=scientific_name,
                                     profiles=profiles, deployment_ids=scope_ids,
                                     reviewer_id=by or None,
                                     include_unreviewed=True)
    ql = (q or "").lower()

    def _keep(c):
        rec = vmap.get((c["detector"], c["deployment_id"], c["file"],
                        reviews.start_ms(c["start_s"])))
        verdict = rec["verdict"] if rec else "not-reviewed"
        if status == "flagged":
            if rec is None or "follow-up" not in rec["annotations"]:
                return False
        elif status and verdict != status:  # not-reviewed or a specific verdict
            return False
        if ql:                             # comment search (clips with a remark)
            remarks = (rec["remarks"] or "") if rec else ""
            if ql == "*":
                if not remarks.strip():
                    return False
            elif ql not in remarks.lower():
                return False
        return True

    return [c for c in pool if _keep(c)]


def _parse_mode(mode: str, cls: str) -> tuple[str, str]:
    """Split a clip mode key ('top', 'random:perch') into its rule and detector; an
    unknown key reads as top of the first detector."""
    dets = settings.class_detectors(cls)
    if mode in ("random", "all"):
        return mode, (dets[0] if dets else settings.profile_for_class(cls))
    if ":" in mode:
        rule, det = mode.split(":", 1)
        if rule in ("top", "bottom", "random") and det in dets:
            return rule, det
    return "top", (dets[0] if dets else settings.profile_for_class(cls))


def _human_verdict_counts(scope_ids) -> dict[str, reviews.VerdictTally]:
    """Verdict counts on reviewer-added rows, by canonical scientific name."""
    out: dict[str, reviews.VerdictTally] = {}
    for sci, vc in reviews.verdict_counts_by_sci(reviews.HUMAN_PROFILE, scope_ids).items():
        pm = out.setdefault(db.canonical_sci(sci), {})
        for v, n in vc.items():
            pm[v] = pm.get(v, 0) + n
    return out


def _stage_text(plan: order.Plan) -> str:
    """The progress row's wording for a pool's stage."""
    if plan.finished:
        return "all reviewed ✓" if plan.census else "Finished ✓"
    more = f"{plan.more_needed:,} more needed"
    if plan.stage == "pilot":
        return f"{more} (pilot of {plan.pilot})"
    if plan.stage == "top-up":
        return f"{more} (top-up)"
    if plan.stage == "census":
        return f"{more} (every clip)"
    return more


def _pool_estimate(pool: order.PoolState) -> dict | None:
    """One pool's precision estimate as template values, or None before the run has a clip.
    `strata` is the co and alone rates over the verified clips, a description that feeds no
    estimate."""
    est = pool.estimate
    if est is None:
        return None
    counts = pool.counts()
    return {"point": est.point, "ci_low": est.ci_low, "ci_high": est.ci_high,
            "lower": est.lower, "upper": est.upper,
            "run": est.run, "run_good": est.run_good, "verified": est.verified,
            "unverified": est.unverified, "known_beyond": est.verified - est.run,
            "pct_uncertain": counts["uncertain"] / est.verified if est.verified else 0.0,
            "finished": pool.plan.finished, "stage": pool.plan.stage,
            "more_needed": pool.plan.more_needed,
            "strata": {k: {"good": g, "verified": n, "rate": (g / n) if n else None}
                       for k, (g, n) in pool.strata_rates().items()}}


def _per_detector_review(cls: str, detail: dict, scope_ids,
                         state: order.ClassState | None = None,
                         human_counts: dict[str, reviews.VerdictTally] | None = None,
                         ) -> tuple[list[dict], int]:
    """Review progress for a species, one row per class detector with a pool, plus the
    `human` row. The second value is the Perch accept and likely count when Perch is the
    species' only detector, else 0."""
    canon = detail["scientific_name"]
    if state is None:
        state = order.ClassState(cls, scope_ids)
    per: list[dict] = []
    for prof in settings.class_detectors(cls):
        pool = state.pool(prof, canon)
        if pool is None:
            continue
        plan = pool.plan
        estimate = _pool_estimate(pool)
        by_location = by_period = []
        if estimate is not None:
            by_location = pool.domain_estimates(pool.deployment_labels())
            for d in by_location:
                d["label"] = db.humanise_location(str(d["label"]))
            by_period = pool.domain_estimates(pool.period_labels())
        per.append({"detector": prof, "label": DETECTOR_LABELS.get(prof, prof),
                    "added": False, "total": pool.size, "reviewed": plan.verified,
                    "plan": plan, "stage_text": _stage_text(plan),
                    "more_needed": plan.more_needed, "done": plan.total - plan.more_needed,
                    "complete": plan.finished, "estimate": estimate,
                    "by_location": by_location, "by_period": by_period,
                    **pool.counts()})
    # Reviewer-added rows (detector `human`) get a row of verdict counts alone.
    if detail["counts"].get(reviews.HUMAN_PROFILE):
        if human_counts is None:
            human_counts = _human_verdict_counts(scope_ids)
        c = {v: human_counts.get(canon, {}).get(v, 0) for v in _REAL_VERDICTS}
        per.append({"detector": reviews.HUMAN_PROFILE,
                    "label": DETECTOR_LABELS[reviews.HUMAN_PROFILE], "added": True,
                    "total": detail["counts"][reviews.HUMAN_PROFILE],
                    "reviewed": sum(c.values()), "plan": None, "stage_text": "",
                    "more_needed": 0, "done": 0, "complete": False, "estimate": None,
                    "by_location": [], "by_period": [], **c})
    # Perch-only gate: a species no other detector caught, with confirmations. `human`
    # is dropped from the test, since a reviewer-added row is a confirmation, not a detector.
    perch_only = set(detail["counts"]) - {reviews.HUMAN_PROFILE} == {"perch"}
    perch_acc = next((d["accept"] + d["likely"] for d in per
                      if d["detector"] == "perch"), 0)
    return per, (perch_acc if perch_only else 0)


def _ordered_species(cls: str, scope: str, sort: str,
                     state: order.ClassState | None = None) -> list[dict]:
    """The class's species rows for a scope with review counts, each detector's precision
    estimate and the clips still needed merged in, in *sort* order. The index and the species
    page's prev/next both read this order."""
    scope_ids = settings.scope_deployment_ids(scope)
    rows = db.species_rows_for_class(cls, scope_ids)
    class_dets = settings.class_detectors(cls)
    if state is None:
        state = order.ClassState(cls, scope_ids)
    # Reviewer-added species merge in after the cached store aggregate, so they stay out
    # of the cache. A species no store has gets a row of its own.
    by_sci = {r["scientific_name"]: r for r in rows}
    for sci, h in reviews.human_species_counts(scope_ids).items():
        canon = db.canonical_sci(sci)
        if db.class_of(canon) != cls:
            continue
        r = by_sci.get(canon)
        if r is None:
            common = h["common_name"]
            r = {"scientific_name": canon, "common_name": common or canon,
                 "counts": {}, "last_obs": h["last_obs"],
                 "display_name": db.display_name_for(canon, common),
                 "total": 0}
            by_sci[canon] = r
            rows.append(r)
        r["counts"][reviews.HUMAN_PROFILE] = h["total"]
        r["total"] = max(r["total"], h["total"])
        r["last_obs"] = max(r["last_obs"] or "", h["last_obs"] or "")
    human_counts = _human_verdict_counts(scope_ids)
    for r in rows:
        merged = {v: 0 for v in _REAL_VERDICTS}
        estimates: dict[str, dict | None] = {}
        todo = 0
        for prof in class_dets:
            pool = state.pool(prof, r["scientific_name"])
            if pool is None:
                continue
            for v, n in pool.counts().items():
                merged[v] += n
            estimates[prof] = _pool_estimate(pool)
            todo += pool.plan.more_needed
        for v, n in human_counts.get(r["scientific_name"], {}).items():
            if v in merged:
                merged[v] += n
        r["estimates"] = estimates
        for v in _REAL_VERDICTS:
            r[v] = merged[v]
        r["reviewed"] = sum(merged.values())
        # The clips still to verify in the detectors' orders. Rows reviewers added have none.
        r["not-reviewed"] = todo

    if sort == "frequency":
        rows.sort(key=lambda r: (-r["total"], r["common_name"]))
    elif sort == "recent":
        rows.sort(key=lambda r: (r["last_obs"] or "", r["common_name"]),
                  reverse=True)
    elif sort in reviews.VERDICTS:
        rows.sort(key=lambda r: (-r[sort], r["common_name"]))
    return rows


def _merge_human_into_detail(detail: dict | None, common_name: str,
                             scope_ids) -> dict | None:
    """Add the reviewer-added rows (detector `human`) to a species detail, or build
    the detail from them when no store has the species. None when the species isn't
    recorded."""
    if detail is not None:
        names = db.synonyms_of(detail["scientific_name"])
        cands = reviews.human_candidates(names, scope_ids)
        if not cands:
            return detail
        canon = detail["scientific_name"]
    else:
        # Resolve the URL name against the human table alone: match the stored
        # common name or the scientific name.
        canon = None
        for sci, h in reviews.human_species_counts(scope_ids).items():
            if common_name in (sci, h["common_name"]):
                canon = db.canonical_sci(sci)
                break
        if canon is None:
            return None
        cands = reviews.human_candidates(db.synonyms_of(canon), scope_ids)
        if not cands:
            return None
        common = next((c["common_name"] for c in cands if c["common_name"]), None)
        detail = {"common_name": common or canon, "scientific_name": canon,
                  "display_name": db.display_name_for(canon, common),
                  "total": 0, "counts": {}, "last_obs": "", "locations": []}
    detail["counts"][reviews.HUMAN_PROFILE] = len(cands)
    detail["total"] = max(detail["total"], len(cands))
    locs = {loc["deployment_id"]: loc for loc in detail["locations"]}
    in_a_store = set(locs)
    for c in cands:
        when = c["detection_datetime"] or ""
        detail["last_obs"] = max(detail["last_obs"] or "", when)
        # Reviewer-added rows count towards a location only where no detection store has the
        # deployment.
        if c["deployment_id"] in in_a_store:
            continue
        L = locs.setdefault(c["deployment_id"],
                            {"deployment_id": c["deployment_id"], "n": 0, "last_obs": ""})
        L["n"] += 1
        L["last_obs"] = max(L["last_obs"], when)
    detail["locations"] = sorted(locs.values(),
                                 key=lambda r: (-r["n"], r["deployment_id"]))
    return detail


# --- Health --------------------------------------------------------------------
@app.get("/healthz")
def healthz():
    """Liveness probe: reviews.ping() opens the review store and runs `SELECT 1`, so an
    unopenable store fails the check."""
    reviews.ping()
    return {"ok": True, "version": app_version()}


# --- Pages ---------------------------------------------------------------------
@app.get("/", response_class=HTMLResponse)
def index(request: Request, cls: str = settings.DEFAULT_CLASS,
          scope: str = settings.DEFAULT_SCOPE, sort: str = db.DEFAULT_SORT):
    _validate_class(cls)
    if sort not in db.SORTS:
        sort = db.DEFAULT_SORT
    species = _ordered_species(cls, scope, sort)
    ctx = _base_ctx(request, cls, scope, sort)
    ctx.update(species=species,
               version=app_version(),
               sites=_site_list(),
               class_detectors=settings.class_detectors(cls),
               detector_thresholds=DETECTOR_THRESHOLDS,
               event_gap_s=int(config.EVENT_GAP_S),
               default_clip_n=settings.DEFAULT_CLIP_N,
               review_confidence=settings.REVIEW_CONFIDENCE,
               totals={"species": len(species),
                       "detections": sum(r["total"] for r in species),
                       "reviewed": sum(r["reviewed"] for r in species)})
    return templates.TemplateResponse(request, "index.html", ctx)


# --- /species/<name> steps ------------------------------------------------------
# species_page reads as a sequence of these named steps.


def _build_pool(class_pool, class_dets, detail, scope_ids, status, q, by=""):
    """The All mode's clip pool: every class row plus the reviewer-added rows in browse
    order, with the review filter applied."""
    pool = list(class_pool)          # a copy: the += below would extend the caller's list
    pool += reviews.human_candidates(db.synonyms_of(detail["scientific_name"]), scope_ids)
    pool.sort(key=db.clip_sort_key)
    return _filter_by_review(pool, status, q, scientific_name=detail["scientific_name"],
                             profiles=[*class_dets, reviews.HUMAN_PROFILE],
                             scope_ids=scope_ids, by=by)


def _order_clips(state: order.ClassState, class_pool: list[dict], canon: str,
                 detectors: list[str], n: int) -> tuple[list[dict], int, bool]:
    """The species' next *n* clips in preset random order across *detectors*, as class-pool
    rows, the clips those pools still need, and whether that count is an estimate (a pool
    still in its pilot)."""
    by_key = {(r["detector"], r["deployment_id"], r["file"], reviews.start_ms(r["start_s"])): r
              for r in class_pool}
    cands = [by_key[k] for k in state.next_clips(canon, detectors, n) if k in by_key]
    more, estimated = 0, False
    for det in detectors:
        pool = state.pool(det, canon)
        if pool is not None:
            more += pool.plan.more_needed
            estimated = estimated or pool.plan.stage == "pilot"
    return cands, more, estimated


def _relisten_slot(state: order.ClassState, class_pool: list[dict], canon: str,
                   detectors: list[str], cands: list[dict], n: int,
                   ) -> tuple[list[dict], tuple | None]:
    """*cands* with a blind re-listen placed among them when the page draws one, and that
    clip's key. A page short of *n* gains the clip and a full page gives up one for it. The
    choice is seeded on the page's clips, so a reload repeats it."""
    if not cands:
        return cands, None
    pool_cands = relisten.candidates(state, canon, detectors)
    seed = "|".join(f"{c['detector']}|{c['file']}|{c['start_s']}" for c in cands)
    key = relisten.choose(pool_cands, n, seed)
    if key is None:
        return cands, None
    by_key = {(r["detector"], r["deployment_id"], r["file"], reviews.start_ms(r["start_s"])): r
              for r in class_pool}
    row = by_key.get(key)
    if row is None:
        return cands, None
    out = list(cands)
    if len(out) < n:
        out.insert(relisten.slot_position(len(out) + 1, seed), row)
    else:
        out[relisten.slot_position(len(out), seed)] = row
    return out, key


def _mark_in_sample(clips: list[dict], cls: str, state: order.ClassState,
                    scope_ids: list[str] | None) -> None:
    """Set `in_sample` on every detector row of the page's clips. Only the template's
    "counts" tag reads the key: a verdict on any row is stored and goes into the precision
    estimate whatever its value."""
    states = {cls: state}
    lines: dict[str, list[tuple[dict, tuple]]] = {}
    for c in clips:
        for o in (*c["own_lines"], *c["co_species"], *c["cross_grid"]):
            sci = db.canonical_sci(o["scientific_name"])
            ocls = db.class_of(sci)
            if ocls not in states:
                states[ocls] = order.ClassState(ocls, scope_ids)
            lines.setdefault(ocls, []).append(
                (o, (o["source_profile"], sci, c["deployment_id"], c["file"],
                     reviews.start_ms(o["start_s"]))))
    for ocls, items in lines.items():
        marks = states[ocls].in_sample_many([key for _, key in items])
        for (o, _key), mark in zip(items, marks, strict=True):
            o["in_sample"] = mark


def _collapse_pairs(cands: list[dict], n: int | None = None) -> list[dict]:
    """The cards for one species' detections (*cands*), the first *n* when given. A detection
    that another card shows as a verdict line gets no card. On one grid the card goes to the
    detector listed first in config.GRID_GROUPS, and across grids to the longer window."""
    cross: dict[str, set[str]] = {}

    def covers(host: dict, line: dict) -> bool:
        gid = settings.grid_of(host["detector"])
        if gid is not None and gid == settings.grid_of(line["detector"]):
            rank = config.GRID_GROUPS[gid].index
            return (rank(host["detector"]) < rank(line["detector"])
                    and reviews.start_ms(host["start_s"]) == reviews.start_ms(line["start_s"]))
        hw, lw = settings.window_s(host["detector"]), settings.window_s(line["detector"])
        if hw is None or lw is None or hw <= lw:
            return False
        if host["detector"] not in cross:
            cross[host["detector"]] = set(settings.cross_grid_profiles(host["detector"]))
        return (line["detector"] in cross[host["detector"]]
                and line["start_s"] < host["end_s"] and line["end_s"] > host["start_s"])

    by_file: dict[tuple[str, str], list[dict]] = {}
    seen: list[dict] = []
    dropped: set[int] = set()
    n_kept = 0
    for c in cands:
        group = by_file.setdefault((c["deployment_id"], c["file"]), [])
        if any(id(k) not in dropped and covers(k, c) for k in group):
            continue
        for k in group:
            if id(k) not in dropped and covers(c, k):
                dropped.add(id(k))
                n_kept -= 1
        group.append(c)
        seen.append(c)
        n_kept += 1
        if n is not None and n_kept >= n:
            break
    return [c for c in seen if id(c) not in dropped]


def _paginate(pool, n, page, after, before):
    """One page of *pool*, which must be in db.clip_sort_key() order, and its pagination
    fields. A cursor (*after* or *before*) takes precedence over *page*."""
    total_all = len(pool)
    keys = [db.clip_sort_key(c) for c in pool]
    ak, bk = _decode_cursor(after), _decode_cursor(before)
    if ak is not None:
        start = next((i for i, k in enumerate(keys) if k > ak), total_all)
    elif bk is not None:
        end = next((i for i, k in enumerate(keys) if k >= bk), total_all)
        start = max(0, end - n)
    else:
        start = max(0, (page - 1) * n)
    if start >= total_all:                     # clamp past-the-end to the last page
        start = max(0, ((total_all - 1) // n) * n) if total_all else 0
    cands = pool[start:start + n]
    has_next = start + len(cands) < total_all
    pagination = {
        "page": (start // n) + 1, "pages": max(1, (total_all + n - 1) // n),
        "total": total_all, "has_prev": start > 0, "has_next": has_next,
        "prev_cursor": _encode_cursor(keys[start]) if (start > 0 and cands) else "",
        "next_cursor": (_encode_cursor(keys[start + len(cands) - 1])
                        if (has_next and cands) else "")}
    return cands, pagination


def _enrich_clip(c, det, human_by_window, store_con):
    """A clip row with everything read from the detection stores. _attach_reviews() adds
    the review fields. *store_con* gives the request's open connection for a profile."""
    cdet = c.get("detector", det)        # a pooled random clip carries its own detector
    # A human clip has no detection store. Its window queries run on the grid of the
    # detector it was added from.
    if cdet == reviews.HUMAN_PROFILE:
        grid_prof = c.get("source_profile") or settings.DEFAULT_PROFILE
    else:
        grid_prof = cdet
    # Both queries return the clip's own species too. own_lines takes it out below.
    same_grid = db.same_window_co_species(
        grid_prof, c["deployment_id"], c["file"], c["start_s"], c["end_s"],
        cons={p: store_con(p)
              for p in settings.grid_group_for(grid_prof)})
    cross_grid = db.cross_grid_overlaps(
        grid_prof, c["deployment_id"], c["file"], c["start_s"], c["end_s"],
        cons={p: store_con(p)
              for p in settings.cross_grid_profiles(grid_prof)})
    # Species reviewers added to this window (the `human` detector), except the clip's own.
    human_rows = []
    for h in human_by_window.get(
            (c["deployment_id"], c["file"], reviews.start_ms(c["start_s"])), ()):
        sci = db.canonical_sci(h["scientific_name"])
        if sci == db.canonical_sci(c["scientific_name"]):
            continue
        human_rows.append({
            "source_profile": reviews.HUMAN_PROFILE,
            "scientific_name": sci,
            "common_name": h["common_name"] or sci,
            "display_name": db.display_name_for(sci, h["common_name"]),
            "cls": db.class_of(sci), "confidence": None,
            "start_s": h["start_s"], "end_s": h["end_s"],
            # withdrawn: the creating reviewer rejected the row
            "withdrawn": h.get("withdrawn", False)})
    # The window slots are assigned over every overlapping window before the clip's own
    # species is split out, so an own line and a cross-grid row from one window share a slot.
    db.assign_cross_grid_windows(cross_grid)
    own_sci = db.canonical_sci(c["scientific_name"])
    own_lines = [{**o, "same_grid": True, "fully_contained": True} for o in same_grid
                 if o["scientific_name"] == own_sci and o["source_profile"] != cdet]
    own_lines += [o for o in cross_grid if o["scientific_name"] == own_sci]
    co_species = [o for o in same_grid if o["scientific_name"] != own_sci]
    cross_grid = [o for o in cross_grid if o["scientific_name"] != own_sci]
    return {**c, "source_profile": cdet,
            "own_lines": own_lines, "co_species": co_species,
            "cross_grid": cross_grid, "human_rows": human_rows,
            # dawn/day/dusk/night period, None when the clip cannot be placed
            "sun": sun.clip_sun(c),
            # the grid's nominal window length (s). A truncated final window is shorter.
            "window_s": settings.window_s(grid_prof)}


def _attach_reviews(prepared):
    """Attach review fields to each enriched row and its own-line, co-species, cross-grid
    and human rows, from one bulk query for the page. `rkey` is the detection's review key
    as one string, the same on every element that is that detection."""
    def rows_of(p):
        return (*p["own_lines"], *p["co_species"], *p["cross_grid"], *p["human_rows"])

    def review_key(row, p):
        return (row["source_profile"], p["deployment_id"], p["file"],
                reviews.start_ms(row["start_s"]), db.canonical_sci(row["scientific_name"]))

    review_keys = []
    for p in prepared:
        review_keys.append(review_key(p, p))
        for o in rows_of(p):
            review_keys.append(review_key(o, p))
    revs = reviews.reviews_for_keys(review_keys)
    # The other reviewers' rows for the same keys.
    others = reviews.others_reviews_for_keys(review_keys)

    def rkey(key):
        return "|".join(str(k) for k in key)

    clips = []
    for p in prepared:
        key = review_key(p, p)
        rev = revs[key]
        for o in rows_of(p):
            okey = review_key(o, p)
            orv = revs[okey]
            o["verdict"] = orv["verdict"]
            o["remarks"] = orv["remarks"]
            o["others"] = others[okey]
            o["rkey"] = rkey(okey)
        clips.append({**p, "verdict": rev["verdict"],
                      "remarks": rev["remarks"],
                      "annotations": rev["annotations"],
                      "others": others[key], "rkey": rkey(key)})
    return clips


def _prev_next_species(common_name, cls, scope, sort, state):
    """prev/next in the index sort order. Returns (prev, next, labels)."""
    ordered_rows = _ordered_species(cls, scope, sort, state=state)
    ordered = [r["common_name"] for r in ordered_rows]
    labels = {r["common_name"]: r.get("display_name") or r["common_name"]
              for r in ordered_rows}
    prev_sp = next_sp = None
    if common_name in ordered:
        i = ordered.index(common_name)
        prev_sp = ordered[i - 1] if i > 0 else None
        next_sp = ordered[i + 1] if i < len(ordered) - 1 else None
    return prev_sp, next_sp, labels


def _clip_help(rule, spaced, n, det, class_dets, detail, status, q, draw_from,
               pagination, more_needed, *, clip: str = "", dep: str = "",
               found: bool = True, estimated: bool = False):
    """The sentence above the clip list, for the single-clip link or the current list mode."""
    gap = settings.CLIP_MIN_GAP_MIN
    det_lbl = DETECTOR_LABELS.get(det, det)
    if clip:
        file, _, start = clip.rpartition("@")      # named as typed in the address
        name = f"{file} @{start}s" if _parse_clip(clip) else clip
        where = f" in {dep}" if dep else ""
        if not found:
            return (f"No clip {name}{where} for this species in this scope — the link "
                    f"may be stale (a re-aggregated store, another class or scope), or "
                    f"the address mistyped. Pick a mode above to browse instead.")
        return (f"Just the clip {name}{where}, from a link. Its verdict counts like "
                f"any other; pick a mode above to browse the species.")
    if rule == "all":
        pooled = " across all detectors" if len(class_dets) > 1 else ""
        filt = "unreviewed " if status == "not-reviewed" else f"{status} " if status else ""
        searched = f' matching "{q}"' if q else ""
        return (f"All {filt}detections{pooled}{searched}, in time order — page "
                f"{pagination['page']} of {pagination['pages']} "
                f"({pagination['total']:,} clip(s)). Page through to review the "
                f"species completely.")
    if rule == "random":
        lbl = f"{DETECTOR_LABELS.get(draw_from, draw_from)}'s" if draw_from else "the"
        across = (" across all detectors" if not draw_from and len(class_dets) > 1 else "")
        if not more_needed and not found:
            return ("The precision estimate is finished, no more random clips needed. "
                    "Top, Lowest and All still show every clip.")
        if not more_needed:
            return (f"The precision estimate is finished, no more random clips needed. "
                    f"The next {n} clips of {lbl} preset order{across} are below for anyone "
                    f"who wants to go on. Top, Lowest and All still show every clip.")
        about = "an estimated " if estimated else ""
        return (f"The next {min(n, more_needed)} clips of {lbl} preset random order"
                f"{across}, {about}{more_needed:,} still to review. Mark a clip you cannot "
                f"place uncertain rather than skipping it.")
    if spaced:
        word = "most" if rule == "top" else "least"
        return (f"{word.capitalize()}-confident {det_lbl} calls, each ≥{gap} min "
                f"apart per location: a spread of distinct examples rather than "
                f"one calling bout. (Confidence compares only within {det_lbl}.)")
    return f"All {detail['total']} {det_lbl} detection(s) for this species."


def _draw_params(*, scope: str, scope_ids: list[str] | None, status: str, q: str, n: int,
                 pool_n: int, page: int | None, clip: str, by: str,
                 order_salt: str = "") -> dict:
    """The draw context stamped on each clip row (data-draw) and saved with its verdict as
    draw_params. scope_ids None means unscoped."""
    draw_params = {
        "scope": scope, "scope_ids": scope_ids, "status": status, "q": q,
        "n": n, "pool_n": pool_n,
        "app": app_version(),
    }
    if page is not None:
        draw_params["page"] = page
    if clip:
        draw_params["clip"] = clip
    if by:
        draw_params["by"] = by
    if order_salt:
        draw_params["order_salt"] = order_salt
    return draw_params


def _species_assets_ctx(asset_profile: str, scientific_name: str) -> dict:
    """Template context for a species' photo, reference clips and conservation status."""
    return dict(
        asset_profile=asset_profile,
        has_photo=_photo_file(asset_profile, scientific_name) is not None,
        photo_credit=_photo_credit(asset_profile, scientific_name),
        has_reference=_reference_file(asset_profile, scientific_name) is not None,
        reference_count=len(_reference_files(asset_profile, scientific_name)),
        report_reasons=settings.REFERENCE_REPORT_REASONS,
        reference_credit=_reference_credit(asset_profile, scientific_name),
        reference_clip_credits=_reference_clip_credits(asset_profile, scientific_name),
        conservation=_conservation_status(asset_profile, scientific_name),
        advisory=db.advisory_for(scientific_name))


def _review_controls_ctx() -> dict:
    """Template context for the verdict, annotation and species controls."""
    species = db.all_species()
    return dict(
        verdicts=reviews.VERDICTS,
        clip_pad_s=settings.CLIP_PAD_S,
        annotation_groups=settings.ANNOTATION_GROUPS,
        verdict_help=reviews.VERDICT_HELP,
        annotation_labels={k: v
                           for g in settings.ANNOTATION_GROUPS.values()
                           for k, v in g["options"].items()},
        species_options=species)


@app.get("/species/{common_name}", response_class=HTMLResponse)
def species_page(request: Request, common_name: str,
                 cls: str = settings.DEFAULT_CLASS,
                 scope: str = settings.DEFAULT_SCOPE, sort: str = db.DEFAULT_SORT,
                 mode: str = "", n: int | None = None,
                 page: int = 1, status: str | None = None,
                 q: str = "", after: str = "", before: str = "", by: str = "",
                 clip: str = "", dep: str = ""):
    _validate_class(cls)
    if sort not in db.SORTS:
        sort = db.DEFAULT_SORT
    # `clip=<file>@<start_s>` shows only that clip in the all mode, whatever mode was given,
    # and `dep=` narrows it to one deployment. An unmatched address shows the empty state.
    clip = (clip or "").strip()
    clip_key = _parse_clip(clip) if clip else None
    if clip:
        mode = "all"
    scope_ids = settings.scope_deployment_ids(scope)
    # Any other name for an indexed species redirects to the common name the index links.
    key =db.species_key_for(cls, common_name, scope_ids)
    if key is not None and key != common_name:
        from urllib.parse import quote
        return RedirectResponse(f"/species/{quote(key)}?{request.url.query}",
                                status_code=303)
    # `by` must be another reviewer with rows in the store. Any other value falls back to
    # the reviewer's own verdicts.
    me = reviews.current_reviewer().reviewer_id
    other_reviewers = [r for r in reviews.reviewers_with_verdicts()
                       if r["reviewer_id"] != me]
    by_labels = {r["reviewer_id"]: r["display_name"] for r in other_reviewers}
    by = by if by in by_labels else ""
    detail = db.species_detail_for_class(cls, common_name, scope_ids)
    detail = _merge_human_into_detail(detail, common_name, scope_ids)
    if detail is None:
        # The species has no rows in this class: back to the index rather than a 404.
        from urllib.parse import urlencode
        return RedirectResponse(
            "/?" + urlencode({"cls": cls, "scope": scope, "sort": sort}),
            status_code=303)

    # Photo, reference and conservation assets come from the first detector with this
    # species (counts is in class_detectors order).
    asset_profile = next(iter(detail["counts"]), settings.profile_for_class(cls))
    class_dets = settings.class_detectors(cls)

    modes = _clip_modes(cls, detail["counts"])
    if mode not in {m["key"] for m in modes}:
        # No or unknown mode: the preset order, pooled across the class's detectors.
        mode = "random"
    rule, det = _parse_mode(mode, cls)

    canon = detail["scientific_name"]
    # The species' store rows across the class's detectors, the rows the clip modes serve.
    class_pool = db.all_clip_candidates(class_dets, canon, scope_ids)
    # The reviewer's verdicts over the class, read once for every reader on this page.
    state = order.ClassState(cls, scope_ids)
    per_detector, perch_unique_accepted = _per_detector_review(cls, detail, scope_ids,
                                                               state=state)

    n_explicit = n is not None
    n = _clip_n(request, n)
    # 'draw from': mode=random:<detector> serves one detector's order alone.
    draw_from = det if (rule == "random" and ":" in mode) else ""
    # The status filter and the search belong to the All mode. The order serves unverified
    # clips only.
    status = _normalise_status(status or "") if rule == "all" else ""
    q = (q or "").strip() if rule == "all" else ""
    pagination = None
    more_needed, estimated = 0, False
    relisten_key = None
    if rule == "all":
        pool = _build_pool(class_pool, class_dets, detail, scope_ids, status, q, by)
        if clip:
            pool = [c for c in pool
                    if clip_key is not None
                    and (c["file"], reviews.start_ms(c["start_s"])) == clip_key
                    and (not dep or c["deployment_id"] == dep)]
        cands, pagination = _paginate(_collapse_pairs(pool), n, page, after, before)
    elif rule == "random":
        dets = [draw_from] if draw_from else class_dets
        # Clips from several detectors can collapse into one card, so len(dets) * n are drawn for n.
        cands, more_needed, estimated = _order_clips(state, class_pool, canon, dets,
                                                     len(dets) * n)
        cands = _collapse_pairs(cands, n)
        cands, relisten_key = _relisten_slot(state, class_pool, canon, dets, cands, n)
    else:
        cands = db.clip_candidates(det, detail["scientific_name"], scope_ids, rule, n)
    # One read connection per store for the loop, then _attach_reviews() reads every review
    # record in one query. test_species_page_perf pins the query count.
    human_by_window = reviews.human_rows_for_windows(
        {(c["deployment_id"], c["file"], reviews.start_ms(c["start_s"]))
         for c in cands})
    with ExitStack() as stores:
        store_cons: dict[str, object] = {}

        def store_con(profile: str):
            """The request's open read connection for *profile*, or None when that
            store is absent (the readers then open their own)."""
            if profile not in store_cons:
                try:
                    store_cons[profile] = stores.enter_context(db.connect(profile))
                except FileNotFoundError:
                    store_cons[profile] = None
            return store_cons[profile]

        prepared = [_enrich_clip(c, det, human_by_window, store_con) for c in cands]

    clips = _attach_reviews(prepared)
    if relisten_key is not None:
        # Blind: the clip reads as unverified, and so does the same detection where it is a
        # row under another clip on the page. Its save goes through record_relisten().
        for c in clips:
            for row in (c, *c["own_lines"], *c["co_species"], *c["cross_grid"]):
                key = (row["source_profile"], c["deployment_id"], c["file"],
                       reviews.start_ms(row["start_s"]))
                if key == relisten_key and db.canonical_sci(row["scientific_name"]) == canon:
                    row.update(verdict="not-reviewed", remarks=None)
                    if row is c:
                        c.update(annotations=[], relisten=True)
    _mark_in_sample(clips, cls, state, scope_ids)
    prev_sp, next_sp, labels = _prev_next_species(common_name, cls, scope, sort, state)

    # 'top'/'bottom' are time-thinned only when there's more to spread than we show.
    spaced = rule in ("top", "bottom") and detail["total"] > n
    clip_help = _clip_help(rule, spaced, n, det, class_dets, detail, status, q,
                           draw_from, pagination, more_needed, clip=clip, dep=dep,
                           found=bool(cands), estimated=estimated)
    if by and rule == "all" and (status or q):
        clip_help += (f" The status / comment filter is applied to "
                      f"{by_labels[by]}'s verdicts, not yours.")
    if pagination is not None:
        pool_n = pagination["total"]
    elif rule == "random":
        pool_n = sum(detail["counts"].get(p, 0)
                     for p in ([draw_from] if draw_from else class_dets))
    else:
        pool_n = detail["counts"].get(det, 0)
    draw_params = _draw_params(
        scope=scope, scope_ids=scope_ids, status=status, q=q, n=n, pool_n=pool_n,
        page=pagination["page"] if pagination is not None else None,
        clip=clip, by=by, order_salt=reviews.order_salt() if rule == "random" else "")
    draw_json = json.dumps(draw_params, separators=(",", ":"), sort_keys=True)
    ctx = _base_ctx(request, cls, scope, sort)
    ctx.update(detail=detail, clips=clips, mode=mode, rule=rule, n=n,
               draw_json=draw_json, clip=clip,
               pagination=pagination, status=status, search=q,
               by=by, other_reviewers=other_reviewers,
               per_detector=per_detector,
               detector_labels=DETECTOR_LABELS,
               perch_unique_accepted=perch_unique_accepted,
               review_confidence=settings.REVIEW_CONFIDENCE,
               review_margin=settings.REVIEW_MARGIN,
               review_pilot=settings.REVIEW_PILOT,
               clip_help=clip_help,
               clip_modes=modes, clip_n_options=CLIP_N_OPTIONS,
               draw_from=draw_from, more_needed=more_needed,
               clip_gap_min=settings.CLIP_MIN_GAP_MIN, spaced=spaced,
               prev_sp=prev_sp, next_sp=next_sp,
               prev_label=labels.get(prev_sp), next_label=labels.get(next_sp))
    ctx.update(_species_assets_ctx(asset_profile, detail["scientific_name"]))
    ctx.update(_review_controls_ctx())
    resp = templates.TemplateResponse(request, "species.html", ctx)
    if n_explicit:                       # remember the reviewer's own choice, not a default
        resp.set_cookie(CLIP_N_COOKIE, str(n), max_age=60 * 60 * 24 * 365,
                        samesite="lax")
    return resp


@app.get("/how-to-review", response_class=HTMLResponse)
def how_to_review(request: Request, cls: str = settings.DEFAULT_CLASS):
    """The How to review page: the verdict definitions (the same `VERDICT_HELP` the
    buttons show) and the annotation vocabulary, open to every reviewer."""
    _validate_class(cls)
    ctx = _base_ctx(request, cls, settings.DEFAULT_SCOPE, db.DEFAULT_SORT)
    ctx.update(verdicts=reviews.VERDICTS, verdict_help=reviews.VERDICT_HELP,
               annotation_groups=settings.ANNOTATION_GROUPS,
               site_traps=SITE_TRAPS_TEMPLATE.exists(),
               has_advisories=db.has_advisories(),
               relabels=_relabels_for_display(),
               detector_labels=DETECTOR_LABELS)
    return templates.TemplateResponse(request, "how-to-review.html", ctx)


def _relabels_for_display() -> list[dict[str, str]]:
    """The relabel rows with the detector's own name for each label and the name it is shown
    as. When the store already calls the label by the species it is shown as, the scientific
    label stands in."""
    out = []
    for r in db.relabels():
        shown_as = db.display_name_for(r["canonical_name"], None)
        raw = db.display_name_for(r["scientific_name"],
                                  db.common_for(r["detector"], r["scientific_name"]))
        if raw == shown_as:
            raw = r["scientific_name"]
        out.append(dict(r, raw_display=raw, shown_as=shown_as))
    return out


DETECTOR_SOURCES = {"birds": "birdnet", "birdnet3": "birdnet3", "frogs": "vicfrognet",
                    "perch": "perch"}


def _detector_roles() -> list[tuple[str, str, str]]:
    """Every detector with a store, whatever class the reader arrived on, each with the
    classes it serves and its source id. The all-class detectors sort last."""
    roles: dict[str, list[str]] = {}
    for c in settings.CLASSES:
        for prof in settings.class_detectors(c):
            roles.setdefault(prof, []).append(settings.CLASS_LABELS[c].lower())
    return sorted(
        ((DETECTOR_LABELS.get(p, p),
          "every class" if len(cs) == len(settings.CLASSES) else ", ".join(cs),
          DETECTOR_SOURCES.get(p, ""))
         for p, cs in roles.items()),
        key=lambda t: (t[1] == "every class", t[0]))


@app.get("/about", response_class=HTMLResponse)
def about_page(request: Request, cls: str = settings.DEFAULT_CLASS):
    """Detectors, reference sources and their attributions. Open to every reviewer."""
    _validate_class(cls)
    ctx = _base_ctx(request, cls, settings.DEFAULT_SCOPE, db.DEFAULT_SORT)
    ctx.update(detector_roles=_detector_roles())
    return templates.TemplateResponse(request, "about.html", ctx)


@app.get("/deployments", response_class=HTMLResponse, dependencies=OWNER_ONLY)
def deployments_page(request: Request, cls: str = settings.DEFAULT_CLASS,
                     msg: str = ""):
    _validate_class(cls)
    # Storage/review progress is shown for the class's primary detector store.
    profile = settings.profile_for_class(cls)
    ctx = _base_ctx(request, cls, settings.DEFAULT_SCOPE, db.DEFAULT_SORT)
    ctx.update(rows=storage.manager_rows(profile), msg=msg,
               offload_hint=storage.OFFLOAD_HINT,
               reference_reports=reviews.reference_reports(),      # open clip reports
               report_reasons=settings.REFERENCE_REPORT_REASONS,
               report_species={s["scientific_name"]: s for s in db.all_species()})
    return templates.TemplateResponse(request, "deployments.html", ctx)


@app.post("/deployments/signoff", dependencies=OWNER_ONLY)
def deployments_signoff(dep_id: str = Form(...), signed_off: str = Form("0"),
                        cls: str = Form(settings.DEFAULT_CLASS)):
    """Record or clear a deployment's sign-off from the deployments page form."""
    on = signed_off in ("1", "true", "on", "yes")
    reviews.set_signoff(dep_id, on)
    verb = "signed off" if on else "sign-off cleared"
    from urllib.parse import urlencode
    return RedirectResponse(
        "/deployments?" + urlencode({"cls": cls, "msg": f"{dep_id}: {verb}."}),
        status_code=303)


@app.get("/api/activity", dependencies=OWNER_ONLY)
def api_activity():
    """Who has used the app since the last restart (activity.snapshot()), with the
    caller's reviewer id as `me`."""
    snap = activity.snapshot()
    snap["me"] = reviews.current_reviewer().reviewer_id
    return snap


@app.get("/api/storage/signed-off", dependencies=OWNER_ONLY)
def api_signed_off():
    """The sign-off decisions with each deployment's storage state, for the reclaim report."""
    return {"deployments": storage.signed_off_for_apply()}


# --- JSON APIs -----------------------------------------------------------------
@app.get("/api/charts/index")
def api_index_charts(cls: str = settings.DEFAULT_CLASS,
                     scope: str = settings.DEFAULT_SCOPE):
    _validate_class(cls)
    return JSONResponse(charts.index_charts(
        cls, settings.scope_deployment_ids(scope)))


@app.get("/api/charts/index/events")
def api_index_events(cls: str = settings.DEFAULT_CLASS,
                     scope: str = settings.DEFAULT_SCOPE):
    """The hits-vs-vocal-events chart, split out from /api/charts/index so the page
    paints the fast SQL charts first and fills this slower row-level merge in after."""
    _validate_class(cls)
    return JSONResponse(charts.index_events(
        cls, settings.scope_deployment_ids(scope)))


@app.get("/api/charts/species/{common_name}")
def api_species_charts(common_name: str,
                       cls: str = settings.DEFAULT_CLASS,
                       scope: str = settings.DEFAULT_SCOPE):
    _validate_class(cls)
    return JSONResponse(charts.species_charts(
        cls, common_name, settings.scope_deployment_ids(scope)))


@app.get("/api/precision.csv", dependencies=OWNER_ONLY)
def api_precision_csv(cls: str = settings.DEFAULT_CLASS, scope: str = settings.SCOPE_ALL):
    """The per-pair precision table (precision_report.rows) as a CSV download."""
    _validate_class(cls)
    text = precision_report.to_csv(
        precision_report.rows(cls, settings.scope_deployment_ids(scope)))
    return Response(text, media_type="text/csv", headers={
        "Content-Disposition": f'attachment; filename="precision-{cls}-{scope}.csv"'})


@app.get("/api/progress", response_class=HTMLResponse)
def api_progress(request: Request, common_name: str, cls: str = settings.DEFAULT_CLASS,
                 scope: str = settings.DEFAULT_SCOPE):
    """The species page's progress block, re-rendered after a save: every count in it
    moves with a verdict anywhere in the order."""
    _validate_class(cls)
    scope_ids = settings.scope_deployment_ids(scope)
    detail = db.species_detail_for_class(cls, common_name, scope_ids)
    detail = _merge_human_into_detail(detail, common_name, scope_ids)
    if detail is None:
        raise HTTPException(404, f"no {common_name!r} in this class and scope")
    per_detector, perch_unique_accepted = _per_detector_review(cls, detail, scope_ids)
    return templates.TemplateResponse(request, "_progress.html", {
        "per_detector": per_detector, "perch_unique_accepted": perch_unique_accepted,
        "detector_labels": DETECTOR_LABELS,
        "review_confidence": settings.REVIEW_CONFIDENCE,
        "review_margin": settings.REVIEW_MARGIN, "review_pilot": settings.REVIEW_PILOT})


class VerdictIn(BaseModel):
    profile: str
    deployment_id: str
    file: str
    start_s: float
    end_s: float | None = None
    scientific_name: str
    common_name: str | None = None
    confidence: float | None = None
    verdict: str
    reviewer_id: str | None = None
    # remarks: None = unchanged, "" = clear.
    remarks: str | None = None
    # This save's provenance: the clip mode and the row's kind (reviews.ROW_KINDS);
    # None = unknown.
    clip_mode: str | None = None
    row_kind: str | None = None
    # The clip's full annotation set (settings.ANNOTATION_KEYS); None = unchanged, [] = clear.
    annotations: list[str] | None = None
    # The draw context stamped on the clip row (data-draw), sent back as received.
    draw_params: dict | None = None
    # [lo, hi] seconds of the recording heard by save time; None = unknown.
    heard_span: list[float] | None = None
    # A blind re-listen's save (reviews.record_relisten).
    relisten: bool = False


# Save a reviewer's verdict on one clip and return the stored review with its history.
@app.post("/api/verdict")
def api_set_verdict(v: VerdictIn):
    _validate_profile(v.profile)
    v.scientific_name = db.canonical_sci(v.scientific_name)
    if v.verdict not in reviews.VERDICTS:
        raise HTTPException(400, f"invalid verdict {v.verdict!r}")
    rid = identity.writer_id(v.reviewer_id)
    if v.relisten:
        try:
            result = reviews.record_relisten(
                profile=v.profile, deployment_id=v.deployment_id, file=v.file,
                start_s=v.start_s, scientific_name=v.scientific_name, verdict=v.verdict,
                reviewer_id=rid, common_name=v.common_name, confidence=v.confidence,
                remarks=v.remarks, annotations=v.annotations, clip_mode=v.clip_mode,
                row_kind=v.row_kind, draw_params=v.draw_params, heard_span=v.heard_span)
        except LookupError as e:
            raise HTTPException(409, str(e)) from e
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        cur = reviews.get_review(
            profile=v.profile, deployment_id=v.deployment_id, file=v.file,
            start_s=v.start_s, scientific_name=v.scientific_name, reviewer_id=rid)
        hist = reviews.get_history(
            profile=v.profile, deployment_id=v.deployment_id, file=v.file,
            start_s=v.start_s, scientific_name=v.scientific_name)
        return {"ok": True, **cur, "history": hist, "relisten": result}
    try:
        reviews.set_verdict(
            profile=v.profile, deployment_id=v.deployment_id, file=v.file,
            start_s=v.start_s, scientific_name=v.scientific_name,
            common_name=v.common_name, confidence=v.confidence, verdict=v.verdict,
            reviewer_id=rid, remarks=v.remarks,
            annotations=v.annotations, clip_mode=v.clip_mode, row_kind=v.row_kind,
            draw_params=v.draw_params, heard_span=v.heard_span)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    cur = reviews.get_review(
        profile=v.profile, deployment_id=v.deployment_id, file=v.file,
        start_s=v.start_s, scientific_name=v.scientific_name, reviewer_id=rid)
    hist = reviews.get_history(
        profile=v.profile, deployment_id=v.deployment_id, file=v.file,
        start_s=v.start_s, scientific_name=v.scientific_name)
    out = {"ok": True, **cur, "history": hist}
    if v.profile == reviews.HUMAN_PROFILE:
        # whether this save withdrew or restored the human row
        out["withdrawn"] = reviews.human_row_withdrawn(
            deployment_id=v.deployment_id, file=v.file, start_s=v.start_s,
            scientific_name=v.scientific_name)
    return out


class ConfirmIn(BaseModel):
    """Body of the confirm action: save the caller's verdict as a copy of `from_reviewer`'s,
    read from the store at write time. clip_mode, row_kind, draw_params and heard_span
    describe the caller's own save."""
    profile: str
    deployment_id: str
    file: str
    start_s: float
    end_s: float | None = None
    scientific_name: str
    common_name: str | None = None
    confidence: float | None = None
    from_reviewer: str
    reviewer_id: str | None = None
    clip_mode: str | None = None
    row_kind: str | None = None
    draw_params: dict | None = None
    heard_span: list[float] | None = None


@app.post("/api/verdict/confirm")
def api_confirm_verdict(c: ConfirmIn):
    _validate_profile(c.profile)
    c.scientific_name = db.canonical_sci(c.scientific_name)
    rid = identity.writer_id(c.reviewer_id)
    try:
        reviews.confirm_verdict(
            profile=c.profile, deployment_id=c.deployment_id, file=c.file,
            start_s=c.start_s, scientific_name=c.scientific_name,
            from_reviewer=c.from_reviewer,
            common_name=c.common_name, confidence=c.confidence, reviewer_id=rid,
            clip_mode=c.clip_mode, row_kind=c.row_kind, draw_params=c.draw_params,
            heard_span=c.heard_span)
    except LookupError as e:
        raise HTTPException(404, str(e)) from e
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    cur = reviews.get_review(
        profile=c.profile, deployment_id=c.deployment_id, file=c.file,
        start_s=c.start_s, scientific_name=c.scientific_name, reviewer_id=rid)
    hist = reviews.get_history(
        profile=c.profile, deployment_id=c.deployment_id, file=c.file,
        start_s=c.start_s, scientific_name=c.scientific_name)
    return {"ok": True, **cur, "history": hist}


class SpeciesAddIn(BaseModel):
    """Body of the add-species action: a `human`-detector detection row on the clip's
    window, with its first verdict. `species` is typed text (_resolve_species_input())."""
    deployment_id: str
    file: str
    start_s: float
    end_s: float
    species: str
    verdict: str
    site: str | None = None
    location: str | None = None
    detection_datetime: str | None = None
    source_profile: str | None = None          # detector of the clip it was added on
    source_scientific_name: str | None = None  # that clip's species (provenance)
    reviewer_id: str | None = None
    clip_mode: str | None = None
    draw_params: dict | None = None
    heard_span: list[float] | None = None


# Verdicts a reviewer-added row can be created with; later changes go through /api/verdict.
_ADD_VERDICTS = ("accept", "likely", "uncertain")


def _resolve_species_input(text: str) -> tuple[str, str | None]:
    """Resolve typed species text — a picker label, a scientific name or a synonym —
    to the canonical scientific name and its display name (None when that is the
    scientific name itself). Unknown text is kept as typed: the row is still real."""
    text = text.strip()
    sci, common = text, None
    canon_typed = db.canonical_sci(text)      # the picker is canonical-only
    for s in db.all_species():
        if text in (s["label"], s["scientific_name"]) or canon_typed == s["scientific_name"]:
            sci = s["scientific_name"]
            suffix = f" ({sci})"                 # label = 'Common (Scientific)'
            if s["label"].endswith(suffix):
                common = s["label"][: -len(suffix)]
            break
    canon = db.canonical_sci(sci)
    disp = db.display_name_for(canon, common)
    return canon, (disp if disp != canon else None)


def _listed_in_window(a: SpeciesAddIn, scientific_name: str) -> str | None:
    """The refusal sentence when the window already lists *scientific_name* (canonical) — as the
    clip's own species, a same-grid co-species, a cross-grid overlap or an earlier
    hand add — else None."""
    def refusal(name: str, where: str, then: str = "set its verdict instead") -> str:
        return f"{name} {where} — {then}"

    own = None
    if a.source_scientific_name:
        own, own_common = _resolve_species_input(a.source_scientific_name)
        if own == scientific_name:
            return refusal(own_common or own, "is this clip's own species")
    # The window's rows are read under the clip's grid — for a human clip, the grid
    # of the detector it was added from (mirrors _enrich_clip); an unknown or
    # missing source falls back to the default profile's grid.
    grid_prof = settings.DEFAULT_PROFILE
    if a.source_profile in settings.PROFILES:
        grid_prof = a.source_profile
    elif a.source_profile == reviews.HUMAN_PROFILE and own:
        for h in reviews.human_rows_for_window(a.deployment_id, a.file, a.start_s):
            if (db.canonical_sci(h["scientific_name"]) == own
                    and h.get("source_profile") in settings.PROFILES):
                grid_prof = h["source_profile"]
                break
    listed = [*db.same_window_co_species(grid_prof, a.deployment_id, a.file,
                                         a.start_s, a.end_s),
              *db.cross_grid_overlaps(grid_prof, a.deployment_id, a.file,
                                      a.start_s, a.end_s)]
    for o in listed:
        if o["scientific_name"] == scientific_name:
            det = DETECTOR_LABELS.get(o["source_profile"], o["source_profile"])
            return refusal(o["display_name"] or o["common_name"],
                           f"is already on this window ({det})")
    for h in reviews.human_rows_for_window(a.deployment_id, a.file, a.start_s):
        if db.canonical_sci(h["scientific_name"]) == scientific_name:
            name = db.display_name_for(scientific_name, h["common_name"])
            if h["withdrawn"]:
                return refusal(name, "was added by hand and withdrawn (Human)",
                               "any other verdict on that row restores it")
            return refusal(name, "was already added by hand (Human)")
    return None


@app.post("/api/species/add")
def api_add_species(a: SpeciesAddIn):
    if a.verdict not in _ADD_VERDICTS:
        raise HTTPException(
            400, f"invalid add verdict {a.verdict!r}; choose from {_ADD_VERDICTS}")
    if not a.species.strip():
        raise HTTPException(400, "species is required")
    sci, common = _resolve_species_input(a.species)
    if (why := _listed_in_window(a, sci)):
        raise HTTPException(409, why)
    rid = identity.writer_id(a.reviewer_id)
    # The detection row and its first verdict commit together or not at all.
    try:
        with reviews.transaction() as con:
            row = reviews.add_human_detection(
                deployment_id=a.deployment_id, file=a.file, start_s=a.start_s,
                end_s=a.end_s, scientific_name=sci, common_name=common,
                site=a.site, location=a.location,
                detection_datetime=a.detection_datetime,
                source_profile=a.source_profile,
                source_scientific_name=a.source_scientific_name,
                reviewer_id=rid, con=con)
            reviews.set_verdict(
                profile=reviews.HUMAN_PROFILE, deployment_id=a.deployment_id,
                file=a.file, start_s=a.start_s, scientific_name=sci,
                common_name=common, confidence=None, verdict=a.verdict,
                reviewer_id=rid, clip_mode=a.clip_mode, row_kind="human",
                draw_params=a.draw_params, heard_span=a.heard_span, con=con)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    return {"ok": True, "row": {
        "profile": reviews.HUMAN_PROFILE,
        "scientific_name": sci,
        "common_name": common or sci,
        "display_name": db.display_name_for(sci, common),
        "cls": db.class_of(sci),
        "verdict": a.verdict,
        "start_s": row["start_s"], "end_s": row["end_s"],
        "detector_label": DETECTOR_LABELS[reviews.HUMAN_PROFILE],
        "detector_tooltip": DETECTOR_TOOLTIPS[reviews.HUMAN_PROFILE]}}


@app.post("/api/backup", dependencies=OWNER_ONLY)
def api_backup():
    """Snapshot reviews.sqlite to a timestamped file in settings.BACKUP_DIR. The stamp
    carries microseconds because VACUUM INTO refuses an existing destination."""
    ts = datetime.now().strftime("%Y-%m-%dT%H%M%S.%f")
    dest = settings.BACKUP_DIR / f"reviews-{ts}.sqlite"
    try:
        out = reviews.backup(dest)
        size = out.stat().st_size
    except OSError as e:
        raise HTTPException(500, f"backup failed ({settings.BACKUP_DIR}): {e}") from e
    except sqlite3.Error as e:
        # An existing destination or a locked store: transient, so 409 not 500.
        raise HTTPException(409, f"backup failed ({settings.BACKUP_DIR}): {e}") from e
    return {"ok": True, "path": str(out), "size_bytes": size,
            "size_mb": round(size / 1_048_576, 2)}


@app.get("/api/history")
def api_history(profile: str, deployment_id: str, file: str, start_s: float,
                scientific_name: str):
    _validate_profile(profile)
    return {"history": reviews.get_history(
        profile=profile, deployment_id=deployment_id, file=file,
        start_s=start_s, scientific_name=db.canonical_sci(scientific_name))}


# --- Audio + photo -------------------------------------------------------------
@app.get("/audio/clip")
def audio_clip(profile: str, common_name: str, deployment_id: str,
               file: str, start_s: float, end_s: float, scientific_name: str):
    _validate_profile(profile)
    try:
        path = clips_cache.extract_clip(
            profile=profile, common_name=common_name, deployment_id=deployment_id,
            file=file, start_s=start_s, end_s=end_s,
            scientific_name=scientific_name)
    except clips_cache.ClipCutError as e:
        raise HTTPException(500, f"could not cut the clip: {e}.") from e
    if path is None:
        raise HTTPException(404, "source recording not found.")
    # FileResponse serves HTTP Range requests, so <audio> seeking works.
    return FileResponse(path, media_type="audio/wav")


def _resolve_reference(profile: str, common_name: str,
                       scientific_name: str | None = None
                       ) -> tuple[str | None, str, list[Path]]:
    """The scientific name, the profile whose tree holds its reference files, and those
    files, for a displayed name. A given *scientific_name* must be a known species. The
    files are searched in every profile's tree, the requesting profile first."""
    order = dict.fromkeys([profile, *settings.PROFILES])
    sci = None
    if scientific_name:
        canon = db.canonical_sci(scientific_name)   # the picker is canonical-only
        if any(s["scientific_name"] == canon for s in db.all_species()):
            sci = canon
    else:
        for p in order:
            try:
                sci = db.scientific_for(p, common_name)
            except FileNotFoundError:
                continue                               # that store isn't present
            if sci:
                break
    if not sci:
        return None, profile, []
    for p in order:
        files = _reference_files(p, sci)
        if files:
            return sci, p, files
    return sci, profile, []


@app.get("/api/reference/info")
def reference_info(profile: str, common_name: str,
                   scientific_name: str | None = None):
    """Reference-call metadata for the reference panel: the clip count, per-clip credits,
    the confusion advisory and the asset profile (_resolve_reference())."""
    _validate_profile(profile)
    sci, asset_profile, files = _resolve_reference(profile, common_name,
                                                   scientific_name)
    if sci is None:
        raise HTTPException(404, "unknown species")
    return {"scientific_name": sci,
            "asset_profile": asset_profile, "count": len(files),
            "credits": _reference_clip_credits(asset_profile, sci) if files else [],
            "advisory": db.advisory_for(sci)}


class ReferenceReportIn(BaseModel):
    """Body of a reviewer's report that a reference clip is a poor exemplar. `clip_index`
    is the clip's position in the reference switcher."""
    profile: str
    common_name: str
    scientific_name: str | None = None
    clip_index: int = 0
    reasons: list[str] = []
    comment: str | None = None
    reviewer_id: str | None = None


@app.post("/api/reference/report")
def api_reference_report(r: ReferenceReportIn):
    _validate_profile(r.profile)
    sci, asset_profile, files = _resolve_reference(r.profile, r.common_name,
                                                   r.scientific_name)
    if sci is None:
        raise HTTPException(404, "unknown species")
    if not files or not (0 <= r.clip_index < len(files)):
        raise HTTPException(400, f"no reference clip at index {r.clip_index} "
                                 f"({len(files)} served)")
    try:
        return reviews.add_reference_report(
            scientific_name=sci, asset_profile=asset_profile,
            clip_file=files[r.clip_index].name, clip_index=r.clip_index,
            reasons=r.reasons, comment=r.comment,
            reporter_id=identity.writer_id(r.reviewer_id))
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@app.post("/api/reference/report/{report_id}/handle", dependencies=OWNER_ONLY)
def api_reference_report_handle(report_id: int):
    """The owner's "dealt with" mark (replaced or pinned the clip in the tree)."""
    row = reviews.handle_reference_report(report_id, identity.writer_id(None))
    if row is None:
        raise HTTPException(404, "no such report")
    return row


@app.get("/audio/reference")
def audio_reference(profile: str, common_name: str, clip_index: int = 0,
                    scientific_name: str | None = None):
    _validate_profile(profile)
    # `profile` is the asset profile /api/reference/info returned and `common_name`
    # the displayed name, which that profile's store may not know; resolved the
    # same way (see _resolve_reference).
    sci, _asset_profile, files = _resolve_reference(profile, common_name,
                                                    scientific_name)
    if not files or clip_index < 0 or clip_index >= len(files):
        raise HTTPException(404, "no reference call for this species")
    ref = files[clip_index]
    media = "audio/mpeg" if ref.suffix.lower() == ".mp3" else "audio/wav"
    # no-cache: a replaced reference keeps its URL, and a cached copy would play the
    # old sound under the new credit. FileResponse re-sends the body, never a 304.
    return FileResponse(ref, media_type=media,
                        headers={"Cache-Control": "no-cache"})


@app.get("/photo/{profile}/{common_name}")
def species_photo(profile: str, common_name: str):
    _validate_profile(profile)
    try:
        sci = db.scientific_for(profile, common_name)
    except FileNotFoundError:
        sci = None
    p = _photo_file(profile, sci) if sci else None
    if p is not None:
        return FileResponse(p)
    # The placeholder SVG is served same-origin. Its body uses a sanitised character set,
    # and the CSP header forbids any script or external load.
    return Response(content=_placeholder_svg(common_name),
                   media_type="image/svg+xml",
                   headers={"Content-Security-Policy": "default-src 'none'",
                            "Content-Disposition": 'inline; filename="placeholder.svg"'})


# --- File lookups --------------------------------------------------------------
def _species_clip_dir(profile: str, scientific_name: str) -> Path:
    # Assets are keyed on the scientific name (stable across model versions);
    # common names drift and would silently orphan the folder.
    return config.clips_dir(profile) / clips_cache.safe(scientific_name)


_IMG_EXTS = (".jpg", ".jpeg", ".png", ".webp")
REFERENCE_AUDIO_EXTS = (".mp3", ".wav", ".m4a", ".ogg", ".flac")


def _photo_file(profile: str, scientific_name: str) -> Path | None:
    # Folders are keyed on each store's raw scientific name; a merged species' canonical
    # name may differ, so search across the species' synonyms.
    for sci in db.synonyms_of(scientific_name):
        d = _species_clip_dir(profile, sci)
        # The _PHOTO_ prefix also matches the _PHOTO_source.txt sidecar.
        hits = sorted(p for p in glob.glob(str(d / "_PHOTO_*"))
                      if p.lower().endswith(_IMG_EXTS))
        if hits:
            return Path(hits[0])
    return None


def _reference_files(profile: str, scientific_name: str) -> list[Path]:
    """The species' `_REFERENCE_*` audio files in a profile, sorted, from the first of its
    synonym folders that has any."""
    for sci in db.synonyms_of(scientific_name):
        d = _species_clip_dir(profile, sci)
        hits = sorted(p for p in glob.glob(str(d / "_REFERENCE_*"))
                      if p.lower().endswith(REFERENCE_AUDIO_EXTS))
        if hits:
            return [Path(p) for p in hits]
    return []


# Shown in place of a credit for a clip the sidecar has no row for.
CREDIT_UNAVAILABLE = "credit unavailable"


def _blank_credit(filename: str) -> dict:
    """Credit entry for a reference clip with no sidecar row, marked unavailable."""
    return {"display": CREDIT_UNAVAILABLE, "licence": "", "nd": False,
            "trimmed": False, "source_length_s": "", "trim_start_s": "",
            "record": "", "file": filename, "unavailable": True}


def _reference_clip_credits(profile: str, scientific_name: str) -> list[dict]:
    """Credits for the served reference clips, in _reference_files() order, from the
    _REFERENCE_credits.csv sidecar joined on its `file` column. A served clip with no row
    gets _blank_credit(). A row for a clip that is not served is dropped."""
    import csv
    for sci in db.synonyms_of(scientific_name):
        d = _species_clip_dir(profile, sci)
        p = d / "_REFERENCE_credits.csv"
        if p.exists():
            out = []
            try:
                with p.open(newline="", encoding="utf-8") as f:
                    for row in csv.DictReader(f):
                        attribution = row.get("attribution", "")
                        lic = row.get("license", "")
                        short = _short_license(lic)
                        # The licence is split out of the attribution so the template
                        # can colour it alone.
                        display = (attribution.replace(lic, "").rstrip().rstrip(",")
                                   if lic and lic in attribution else attribution)
                        out.append({"display": display, "licence": short,
                                    "nd": references.is_no_derivatives(short),
                                    "trimmed": (row.get("trimmed") or "").strip().lower()
                                    in ("yes", "true", "1"),
                                    "source_length_s": (row.get("source_length_s") or ""),
                                    "trim_start_s": (row.get("trim_start_s") or ""),
                                    "record": row.get("record", ""),
                                    "file": row.get("file", ""),
                                    "unavailable": False})
            except OSError:
                return []
            by_file = {r["file"]: r for r in out if r["file"]}
            served = [f.name for f in _reference_files(profile, scientific_name)]
            orphans = sorted(set(by_file) - set(served))
            if orphans:
                log.warning(
                    "reference credits: %d row(s) in %s name files that are not served "
                    "(stale sidecar?): %s", len(orphans), p, ", ".join(orphans))
            missing = [f for f in served if f not in by_file]
            if missing:
                log.warning(
                    "reference credits: %d served clip(s) have no row in %s, shown as "
                    "'%s': %s", len(missing), p, CREDIT_UNAVAILABLE, ", ".join(missing))
            return [by_file.get(f) or _blank_credit(f) for f in served]
    return []


def _reference_file(profile: str, scientific_name: str) -> Path | None:
    files = _reference_files(profile, scientific_name)
    return files[0] if files else None


def _fmt_license(lic: str) -> str:
    """Tidy a raw licence string for display (iNat gives lowercase 'cc-by')."""
    low = (lic or "").strip().lower()
    return {"cc0": "CC0", "cc-by": "CC BY", "cc-by-sa": "CC BY-SA"}.get(low, lic)


def _clean_author(author: str) -> str:
    """Trim the iNat attribution boilerplate to a bare name (may be empty, e.g.
    CC0's 'no rights reserved' -> '')."""
    import re
    a = author or ""
    a = re.sub(r"^\(c\)\s*", "", a)
    a = re.sub(r",?\s*(some|no) rights reserved.*$", "", a, flags=re.I)
    return a.strip()


def _photo_credit(profile: str, scientific_name: str) -> dict | None:
    """Credit for the species photo, from the first photo_sources.csv row matching any of
    its synonyms."""
    import csv
    path = config.reports_dir(profile) / "photo_sources.csv"
    if not path.exists():
        return None
    names = set(db.synonyms_of(scientific_name))
    try:
        with path.open(newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                if row.get("scientific_name") in names:
                    return {"author": _clean_author(row.get("author", "")),
                            "license": _fmt_license(row.get("license", "")),
                            "page_url": row.get("page_url", ""),
                            "source": row.get("source", "")}
    except OSError:
        return None
    return None


def _short_license(raw: str) -> str:
    """Condense a Creative Commons licence to its standard short label, e.g.
    'http://creativecommons.org/licenses/by-nc-sa/4.0/' -> 'CC BY-NC-SA 4.0'
    and 'CC-BY-4.0' -> 'CC BY 4.0'. Unrecognised values pass through unchanged."""
    import re
    s = (raw or "").strip()
    low = s.lower()
    if not s:
        return ""
    if "publicdomain" in low or "zero" in low or low in ("cc0", "cc-0"):
        return "CC0"
    m = (re.search(r"/licenses/([a-z-]+)/([0-9.]+)", low)        # URL form
         or re.search(r"cc[ -]([a-z-]+?)[ -]([0-9.]+)", low))    # token form
    return f"CC {m.group(1).upper()} {m.group(2)}" if m else s


def _reference_credit(profile: str, scientific_name: str) -> dict | None:
    """Attribution for a species reference clip, read from
    reports/<profile>/reference_sources.csv and matched on scientific name.
    None if not recorded."""
    import csv
    path = config.reports_dir(profile) / "reference_sources.csv"
    if not path.exists():
        return None
    names = set(db.synonyms_of(scientific_name))
    try:
        with path.open(newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                if row.get("scientific_name") in names:
                    attribution = row.get("attribution", "")
                    lic = row.get("license", "")
                    short = _short_license(lic)
                    display = (attribution.replace(lic, short)
                               if lic and short and lic in attribution
                               else attribution)
                    return {"attribution": attribution, "display": display,
                            "record": row.get("record", ""),
                            "source": row.get("source", ""),
                            "license": short}
    except OSError:
        return None
    return None


# Conservation-status severity: higher = more at-risk; 0 = not listed. Drives the
# badge colour (CSS .sev-N) on the species page.
_STATUS_SEVERITY = {
    "critically endangered": 4, "endangered": 3, "vulnerable": 2,
    "near threatened": 1, "rare": 1, "conservation dependent": 1,
}


def _status_badge(epbc: str, region_status: str, region: str) -> dict:
    """Conservation badge from a species' EPBC and regional statuses: regional when set,
    else EPBC."""
    status, scope = ((region_status, region) if region_status
                     else (epbc, "EPBC") if epbc else ("", ""))
    if not status:
        return {"listed": False, "label": "Not listed", "region": "",
                "status": "", "severity": 0}
    return {"listed": True, "label": f"{status} ({scope})", "region": scope,
            "status": status, "severity": _STATUS_SEVERITY.get(status.lower(), 1)}


def _status_title(region: str) -> str:
    """The badge's title attribute, naming the lists the status comes from."""
    lists = f"{region}; EPBC where {region} is absent" if region else "EPBC"
    return f"Conservation status ({lists}), via the Atlas of Living Australia"


def _conservation_status(profile: str, scientific_name: str) -> dict:
    """The conservation badge for *scientific_name* from the profile's conservation_status.csv.
    available is False when the CSV or the species' row is missing."""
    import csv
    path = config.reports_dir(profile) / "conservation_status.csv"
    rows: dict[str, dict] = {}
    if path.exists():
        try:
            with path.open(newline="", encoding="utf-8") as f:
                rows = {r.get("scientific_name", ""): r for r in csv.DictReader(f)}
        except OSError:
            pass
    for name in (scientific_name, *db.synonyms_of(scientific_name)):
        row = rows.get(name)
        if row is not None:
            # A CSV with the vic column is read as region VIC.
            region = row.get("region") or ("VIC" if "vic" in row else "")
            badge = _status_badge(row.get("epbc", ""),
                                  row.get("region_status", row.get("vic", "")), region)
            badge["url"] = row.get("source_url", "")
            badge["title"] = _status_title(region)
            badge["available"] = True
            return badge
    return {**_status_badge("", "", ""), "url": "", "title": "", "available": False}


def _placeholder_svg(common_name: str) -> str:
    initials = "".join(w[0] for w in common_name.split()[:2]).upper()
    # Sanitise: only letters/digits/? survive into the SVG body (no markup chars).
    initials = "".join(ch for ch in initials if ch.isalnum()) or "?"
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" width="320" height="240">'
        '<rect width="100%" height="100%" fill="#2d3b2d"/>'
        f'<text x="50%" y="46%" fill="#9fc29f" font-size="64" font-family="sans-serif" '
        f'text-anchor="middle" dominant-baseline="middle">{initials}</text>'
        '<text x="50%" y="72%" fill="#6f8a6f" font-size="15" font-family="sans-serif" '
        'text-anchor="middle">no photo yet</text></svg>')
