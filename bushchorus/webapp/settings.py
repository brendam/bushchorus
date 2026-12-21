"""
settings.py — the review app's configuration, layered on the pipeline's config.py.

Every setting reads a BUSHCHORUS_* environment variable, with a default that suits a
local development server. reviews.sqlite and the clip cache live under REVIEW_DIR,
which must be a native filesystem: SQLite WAL locking is unreliable on a cloud-synced
folder or a network share (docs/review-app-user.md §Review store). Also here: the scopes,
the taxonomic classes, the analysis-window grids, the reviewer identity, and the
annotation and report vocabularies.
"""
from __future__ import annotations

import os
import re
import shutil
import sys
from collections.abc import Mapping
from pathlib import Path

# Make config.py at the repo root importable (the webapp is one level down).
_BIRDNET_ROOT = Path(__file__).resolve().parent.parent
if str(_BIRDNET_ROOT) not in sys.path:
    sys.path.insert(0, str(_BIRDNET_ROOT))

import config  # noqa: E402  (the pipeline's config.py)

# --- Review store + clip cache (native filesystem) ------------------------------
REVIEW_DIR = config.env_path("BUSHCHORUS_REVIEW_DIR", Path.home() / ".bushchorus")
REVIEWS_DB = REVIEW_DIR / "reviews.sqlite"
CLIP_CACHE_DIR = REVIEW_DIR / "clip-cache"

# Where the on-demand backup snapshot is written, created by reviews.backup(). VACUUM
# INTO writes a static file, so this directory may sit on a network share. The default
# is the container's writable mount, and BUSHCHORUS_BACKUP_DIR overrides it.
BACKUP_DIR = config.env_path("BUSHCHORUS_BACKUP_DIR", Path("/backups"))

# --- Source audio for on-demand clip extraction ---------------------------------
# Clips are cut at request time from the source WAV: the audio mirror (NAS_AUDIO_DIR,
# laid out <site>/<location>/) when configured, else the recordings tree (config.DATA).
# clips_cache.find_source_wav() does the lookup.
def nas_audio_dir_from_env(env: Mapping[str, str]) -> Path | None:
    """The root of the audio mirror from BUSHCHORUS_NAS_AUDIO, or None when unset."""
    v = env.get("BUSHCHORUS_NAS_AUDIO", "").strip()
    return Path(v).expanduser() if v else None


NAS_AUDIO_DIR = nas_audio_dir_from_env(os.environ)

# --- ffmpeg --------------------------------------------------------------------
# The ffmpeg executable. A missing binary fails at the first subprocess call.
FFMPEG = os.environ.get("BUSHCHORUS_FFMPEG") or shutil.which("ffmpeg") or "ffmpeg"

# --- Clip extraction parameters ------------------------------------------------
CLIP_PAD_S = float(os.environ.get("BUSHCHORUS_CLIP_PAD", "1.0"))   # context each side
DEFAULT_TOP_N = 5            # per-species review target; default n of clip_candidates()
DEFAULT_CLIP_N = 20          # species-page clips per page when no ?n= or cookie
CLIP_CACHE_CAP_MB = int(os.environ.get("BUSHCHORUS_CLIP_CACHE_MB", "2048"))  # LRU cap

# Temporal thinning for the top and bottom clip sets: picks come from the CLIP_POOL_N
# most or least confident detections and must be CLIP_MIN_GAP_MIN minutes apart at one
# deployment. The pool backfills the set when spacing cannot fill it.
CLIP_MIN_GAP_MIN = int(os.environ.get("BUSHCHORUS_CLIP_GAP_MIN", "10"))
CLIP_POOL_N = int(os.environ.get("BUSHCHORUS_CLIP_POOL", "500"))

# The precision estimate (order.py): the interval's level and the margin a pool is
# verified to, the pilot that fixes each pool's total, the recording gap that starts a new
# deployment period, and the saves a clip waits after its last verdict event before it can
# come back as a blind re-listen.
REVIEW_CONFIDENCE = float(os.environ.get("BUSHCHORUS_REVIEW_CONFIDENCE", "0.95"))
REVIEW_MARGIN = float(os.environ.get("BUSHCHORUS_REVIEW_MARGIN", "0.10"))
REVIEW_PILOT = int(os.environ.get("BUSHCHORUS_REVIEW_PILOT", "20"))
PERIOD_GAP_DAYS = int(os.environ.get("BUSHCHORUS_PERIOD_GAP_DAYS", "14"))
RELISTEN_GAP = int(os.environ.get("BUSHCHORUS_RELISTEN_GAP", "20"))

# --- Scopes --------------------------------------------------------------------
# A scope is a deployment filter carried in every route: one of the two named scopes
# below, or a single deployment id.
SCOPE_ALL = "all"        # every deployment, every source
SCOPE_BATCH = "batch"    # the deployments under review

# The current batch is the set of deployments under review: BUSHCHORUS_BATCH as a
# comma-separated list of deployment ids, else every deployment not marked skip.
_batch_env = os.environ.get("BUSHCHORUS_BATCH", "").strip()
if _batch_env:
    BATCH_DEPLOYMENTS = [s.strip() for s in _batch_env.split(",") if s.strip()]
else:
    BATCH_DEPLOYMENTS = [d["id"] for d in config.DEPLOYMENTS if not d.get("skip")]

DEFAULT_SCOPE = SCOPE_BATCH
DEFAULT_PROFILE = config.DEFAULT_PROFILE
PROFILES = list(config.PROFILES)

# --- Taxonomic classes (the app's navigation axis) -----------------------------
CLASSES = list(config.CLASSES)
DEFAULT_CLASS = config.DEFAULT_CLASS
CLASS_LABELS = dict(config.CLASS_LABELS)


def class_detectors(cls: str) -> list[str]:
    """The class's detector profiles whose store exists."""
    return [p for p in config.CLASS_DETECTORS.get(cls, ())
            if config.db_path(p).exists()]


def class_for_profile(profile: str) -> str | None:
    """The one class *profile* serves in config.CLASS_DETECTORS, or None when it serves several."""
    classes = [c for c, profs in config.CLASS_DETECTORS.items() if profile in profs]
    return classes[0] if len(classes) == 1 else None


def profile_for_class(cls: str) -> str:
    """The first detector profile configured for the class."""
    profs = config.CLASS_DETECTORS.get(cls, (DEFAULT_PROFILE,))
    return profs[0] if profs else DEFAULT_PROFILE


# --- Analysis-window grids (the multi-species co-review axis) -------------------
# A grid is an analysis-window length shared by profiles (config.GRID_GROUPS). Profiles
# on one grid are reviewed together in one clip. Each function below returns only
# profiles whose store exists.
def grid_of(profile: str) -> str | None:
    """The grid id of a profile, or None when no grid group lists it."""
    for gid, profs in config.GRID_GROUPS.items():
        if profile in profs:
            return gid
    return None


def window_s(profile: str) -> float | None:
    """The profile's nominal analysis-window length in seconds, parsed from its grid id
    ('3s' is 3.0). A stored clip's end_s - start_s can be shorter where the final window
    is truncated at the file end, so the window stepper moves by this value."""
    gid = grid_of(profile)
    if gid is None:
        return None
    try:
        return float(gid.rstrip("s"))
    except ValueError:
        return None


def grid_group_for(profile: str) -> list[str]:
    """The profiles on this profile's grid, itself included, whose store exists."""
    gid = grid_of(profile)
    if gid is None:
        return [profile] if config.db_path(profile).exists() else []
    return [p for p in config.GRID_GROUPS[gid] if config.db_path(p).exists()]


def cross_grid_profiles(profile: str) -> list[str]:
    """The profiles on other grids whose store exists."""
    gid = grid_of(profile)
    return [p for g, profs in config.GRID_GROUPS.items() if g != gid
            for p in profs if config.db_path(p).exists()]

# --- Reviewer identity -----------------------------------------------------------
# Who a verdict is recorded under. The defaults are a neutral placeholder. A deployment
# names its reviewers in the environment: BUSHCHORUS_REVIEWER_ID (the slug written into
# reviews.sqlite), BUSHCHORUS_REVIEWER (its display name), BUSHCHORUS_REVIEWER_EMAIL and
# BUSHCHORUS_REVIEWERS (further reviewers, parsed by parse_reviewers()). With
# BUSHCHORUS_ACCESS_TEAM and BUSHCHORUS_ACCESS_AUD set, identity.py verifies each login
# and maps its email to a reviewer. BUSHCHORUS_PUBLIC_URL is the address the per-clip
# copy-link is built on. Each variable is described in deploy/compose.yml.
_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9._-]*$")


def reviewer_from_env(env: Mapping[str, str]) -> tuple[str, str, str]:
    """The deployment's own reviewer from the environment: reviewer_id, display name
    and email, a neutral placeholder when unset."""
    rid = env.get("BUSHCHORUS_REVIEWER_ID", "reviewer").strip() or "reviewer"
    if not _SLUG_RE.match(rid):
        raise ValueError(f"BUSHCHORUS_REVIEWER_ID must be a slug (a-z 0-9 . _ -), got {rid!r}")
    display = env.get("BUSHCHORUS_REVIEWER", "").strip() or "Reviewer"
    email = env.get("BUSHCHORUS_REVIEWER_EMAIL", "").strip().lower()
    return rid, display, email


def parse_reviewers(spec: str) -> list[tuple[str, str, str]]:
    """Parse BUSHCHORUS_REVIEWERS, `slug:Display Name:email` entries separated by `;`,
    into (slug, display, email) triples. Display and email are optional."""
    out = []
    for entry in spec.split(";"):
        entry = entry.strip()
        if not entry:
            continue
        parts = [p.strip() for p in entry.split(":")]
        rid = parts[0]
        if not _SLUG_RE.match(rid):
            raise ValueError(f"BUSHCHORUS_REVIEWERS entry {entry!r}: {rid!r} is not a slug")
        display = parts[1] if len(parts) > 1 and parts[1] else rid
        email = parts[2].lower() if len(parts) > 2 else ""
        out.append((rid, display, email))
    return out


def public_url_from_env(env: Mapping[str, str]) -> str:
    """BUSHCHORUS_PUBLIC_URL as `scheme://host[:port]` with no trailing slash, or ""
    when unset."""
    raw = env.get("BUSHCHORUS_PUBLIC_URL", "").strip()
    if not raw:
        return ""
    m = re.match(r"^(https?://[^/\s]+)/?$", raw)
    if not m:
        raise ValueError(
            "BUSHCHORUS_PUBLIC_URL must be scheme://host[:port] with no path, "
            f"e.g. https://listen.example.au — got {raw!r}")
    return m.group(1)


REVIEWER_ID, REVIEWER, REVIEWER_EMAIL = reviewer_from_env(os.environ)
PUBLIC_URL = public_url_from_env(os.environ)
REVIEWERS = parse_reviewers(os.environ.get("BUSHCHORUS_REVIEWERS", ""))
ACCESS_TEAM = os.environ.get("BUSHCHORUS_ACCESS_TEAM", "").strip()
ACCESS_AUD = os.environ.get("BUSHCHORUS_ACCESS_AUD", "").strip()

# --- Non-species sound categories -------------------------------------------------
# The noise options of the "sound" annotation group, in the order they are displayed.
NOISE_CATEGORIES = {
    "chainsaw": "Chainsaw",
    "vehicle": "Vehicle / car",
    "train": "Train",
    "gunshot": "Gunshot",
    "aircraft": "Aircraft",
    "machinery": "Other machinery",
    "human-voice": "Human voice",
    "domestic": "Domestic / farm animal",
    "wind": "Wind",
    "rain": "Rain",
    "other-noise": "Other noise",
}

# --- Reference-clip reports ----------------------------------------------------
# The reasons a reviewer can report a reference clip under, multi-select, in display
# order (docs/review-app-user.md §Report a reference clip). Labels are display only.
REFERENCE_REPORT_REASONS = {
    "wrong-species": "Wrong species",
    "species-doubtful": "Species doubtful",
    "silent": "Silent / nothing audible",
    "noise": "Noise swamps the call",
    "other-species": "Other species dominate",
    "mimicry": "Mimicry",
    "not-our-call": "Not the call heard here",
    "too-short": "Too short",
    "too-loud": "Too loud / distorted",
}

# --- Annotation vocabulary -----------------------------------------------------
# Multi-select tags describing a clip independently of its verdict, stored as a sorted
# JSON list in the reviews.sqlite `annotations` column. Each group's `label` is its
# heading on the review form. The `sound` group folds in NOISE_CATEGORIES.
ANNOTATION_GROUPS = {
    "sound": {"label": "heard", "options": {
        "unidentified-frog-insect": "Unid. frog/insect",
        "other-bird": "Other bird",
        **NOISE_CATEGORIES,
        "radio": "Radio",
    }},
    "condition": {"label": "clip", "options": {
        "distant": "Distant",
        "silent": "Silent",
    }},
    "flag": {"label": "", "options": {
        "follow-up": "⚑ follow-up",
    }},
}
ANNOTATION_KEYS = frozenset(
    k for g in ANNOTATION_GROUPS.values() for k in g["options"])


def ensure_dirs() -> None:
    """Create REVIEW_DIR and CLIP_CACHE_DIR."""
    REVIEW_DIR.mkdir(parents=True, exist_ok=True)
    CLIP_CACHE_DIR.mkdir(parents=True, exist_ok=True)


def scope_deployment_ids(scope: str) -> list[str] | None:
    """The deployment ids a scope names: None for all data, the batch list, or the
    scope itself as one deployment id."""
    if scope == SCOPE_ALL:
        return None
    if scope == SCOPE_BATCH:
        return list(BATCH_DEPLOYMENTS)
    return [scope]   # a specific deployment id


def scope_label(scope: str) -> str:
    if scope == SCOPE_ALL:
        return "All data"
    if scope == SCOPE_BATCH:
        return "Current batch"
    return scope
