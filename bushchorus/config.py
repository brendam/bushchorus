"""
Shared configuration for the pipeline scripts and the review web app: paths, analysis
parameters, detector profiles, taxonomic classes, recording sources and the deployment
registry.

A deployment's location is read from its folder by location.resolve_location(), from the
WAVs' GUANO metadata or a DEPLOYMENT.txt sidecar.
"""
from __future__ import annotations

import functools
import logging
import os
import tomllib
from pathlib import Path
from zoneinfo import ZoneInfo

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
ROOT = Path(__file__).resolve().parent
WORKSPACE = ROOT.parent


def env_path(name: str, default: Path) -> Path:
    """A Path from environment variable *name*, or *default* when it is unset or empty."""
    v = os.environ.get(name)
    return Path(v).expanduser() if v else default


# Root of the recordings tree, laid out <site>/<location>/ (BUSHCHORUS_DATA_ROOT). A WAV
# that is only a cloud-sync placeholder reads as empty, and its timestamps fall back to UTC.
DATA = env_path("BUSHCHORUS_DATA_ROOT", WORKSPACE / "data")

# This installation's own material, laid out as the code tree is (BUSHCHORUS_LOCAL_DIR):
# the deployment registry, the site profiles, the Perch tables built for its sites, and
# the results, reports, clips and backups. Git ignores the default folder but its README.
LOCAL = env_path("BUSHCHORUS_LOCAL_DIR", ROOT / "local")

MODELS = ROOT / "models"                         # classifier models and the curated species CSVs
RESULTS = LOCAL / "results"
CLIPS = LOCAL / "clips"
REPORTS = LOCAL / "reports"
# The Perch tables the scripts write for this installation's sites (species_class,
# species_common, allowlist, …). The curated tables they are built from stay in MODELS.
PERCH_TABLES = LOCAL / "models" / "perch"
# The site profiles, profiles/<site>.toml. profile_path() falls back to the shipped
# example beside the code.
PROFILES_DIR = LOCAL / "profiles"
# The strings test_identity.py checks no shipped file contains, one per line.
PRIVATE_STRINGS = LOCAL / "private-strings.local.txt"

# Xeno-canto API key for step06_reference_calls.py. Empty selects its keyless GBIF path.
XENO_CANTO_API_KEY = os.environ.get("XENO_CANTO_API_KEY", "")

# Country a Xeno-canto species search tries first, named as the `cnt:` query tag spells it.
# Empty searches worldwide only.
XC_COUNTRY = os.environ.get("BUSHCHORUS_XC_COUNTRY", "").strip().lower()

# IANA zone for a deployment with no tz and no coordinates (deployment_tz()). Unset is UTC.
LOCAL_TZ = os.environ.get("BUSHCHORUS_LOCAL_TZ", "").strip() or "UTC"

# ISO 3166-1 alpha-2 code of the recording country. GBIF reference-call searches try it first.
# step10 runs the ALA conservation lookup only when it is AU or ALA_REGION is set.
COUNTRY_CODE = os.environ.get("BUSHCHORUS_COUNTRY_CODE", "").strip().upper()

# iNaturalist place id that reference-call and photo searches try before worldwide.
INAT_PLACE_ID = os.environ.get("BUSHCHORUS_INAT_PLACE_ID", "").strip()

# ALA conservationStatuses key for the state or territory list read alongside EPBC.
# Empty reads EPBC only.
ALA_REGION = os.environ.get("BUSHCHORUS_ALA_REGION", "").strip().upper()

# Outputs are per profile (the *_dir(profile) helpers at the end of this file). Importing
# config creates the output and model directories.
for _p in (RESULTS, CLIPS, REPORTS, MODELS, PERCH_TABLES):
    _p.mkdir(parents=True, exist_ok=True)

# ---------------------------------------------------------------------------
# Analysis parameters
# ---------------------------------------------------------------------------
def _env_float(name: str, default: float) -> float:
    """A confidence floor from the environment, or *default* when the variable is unset or
    blank. A value that is not a number names the variable in the error."""
    v = os.environ.get(name, "").strip()
    if not v:
        return default
    try:
        return float(v)
    except ValueError:
        raise ValueError(f"{name} must be a number between 0 and 1, not {v!r}") from None


# The raw floor of the birds and frogs profiles; Perch's two are in its PROFILES entry.
MIN_CONF = _env_float("BUSHCHORUS_MIN_CONF", 0.5)
THREADS = min(8, os.cpu_count() or 1)  # analyser worker threads

# Largest gap in seconds between same-species detections at one deployment that reports
# merge into one vocal event. Events are derived at report time.
EVENT_GAP_S = 5.0

# ---------------------------------------------------------------------------
# Analysis profiles
# ---------------------------------------------------------------------------
# VicFrogNET (frogs) is a custom classifier head for BirdNET (Zenodo DOI
# 10.5281/zenodo.17773400, CC-BY-4.0; Bell, Edwards, Phan & Malerba, RMIT, 2025).
# Download VicFrogNET.zip and unzip it into models/vicfrognet/.
def _find_frog_classifier() -> Path:
    """The VicFrogNET .tflite under models/vicfrognet/, preferring an FP32 file. Returns a
    default path when none is found, because PROFILES calls this at import."""
    d = MODELS / "vicfrognet"
    for pat in ("**/*FP32.tflite", "**/*.tflite"):
        hits = sorted(d.glob(pat))
        if hits:
            return hits[0]
    return d / "VicFrogNET_Model_FP32.tflite"


# The detector profiles, each one detector's settings. `model` is the BirdNET version, read when
# `classifier` is None. `min_conf` is the confidence floor of the raw results CSVs.
# `store_min_conf` is the floor step03_aggregate applies to the detection store, and None keeps
# every raw row. `use_geo` passes the deployment's position to BirdNET's range filter. `use_week`,
# read when `use_geo` is True, adds the folder's midpoint week. Without it the filter uses its
# list for the whole year.
PROFILES = {
    "birds": {"classifier": None, "model": "2.4",    # built-in BirdNET model
              "min_conf": MIN_CONF, "store_min_conf": None, "use_geo": True, "use_week": True},
    "birdnet3": {"classifier": None, "model": "3.0",
                 "min_conf": _env_float("BUSHCHORUS_BIRDNET3_MIN_CONF", 0.25),
                 "store_min_conf": _env_float("BUSHCHORUS_BIRDNET3_STORE_MIN_CONF", 0.5),
                 "use_geo": True, "use_week": False},
    "frogs": {"classifier": _find_frog_classifier(),  # VicFrogNET custom head
              "min_conf": MIN_CONF, "store_min_conf": None, "use_geo": False},
    # Perch 2.0: the "perch" classifier value routes step02_run_birdnet.py to perch_infer.py.
    # The allowlist stands in for the geographic filter.
    "perch": {"classifier": "perch",
              "min_conf": _env_float("BUSHCHORUS_PERCH_MIN_CONF", 0.99),
              # Why 0.999: docs/confidence-thresholds.md §What Bush Chorus does.
              "store_min_conf": _env_float("BUSHCHORUS_PERCH_STORE_MIN_CONF", 0.999),
              "use_geo": False,
              # The species Perch may report, built by scripts/perch_build_allowlist.py.
              "allowlist": PERCH_TABLES / "allowlist.txt"},
}
DEFAULT_PROFILE = "birds"

# --- Analysis-window grids -----------------------------------------------------
# Profiles grouped by analysis-window length. Profiles in one group share window
# boundaries, so their detections in one window are reviewed together.
GRID_GROUPS = {
    "3s": ("birds", "frogs", "birdnet3"),
    "5s": ("perch",),
}

def frog_skip_ids(deployments) -> list[str]:
    """The ids of the deployments whose entry has `frog_skip = true`, which run_all.py leaves
    out of the frogs profile."""
    return [d["id"] for d in deployments if d.get("frog_skip")]


def get_profile(name: str) -> dict:
    if name not in PROFILES:
        raise KeyError(f"unknown profile {name!r}; choose from {list(PROFILES)}")
    return PROFILES[name]


def classifier_file_missing(prof: dict) -> bool:
    """True when the profile's classifier is a file path and that file does not exist.

    A new classifier value that is not a file path must join the (None, "perch") tuple."""
    cls = prof["classifier"]
    return cls not in (None, "perch") and not Path(cls).exists()

# ---------------------------------------------------------------------------
# Taxonomic classes  (the review app's class tabs)
# ---------------------------------------------------------------------------
CLASSES = ("bird", "frog", "mammal", "other")
DEFAULT_CLASS = "bird"
CLASS_LABELS = {"bird": "Birds", "frog": "Frogs", "mammal": "Mammals", "other": "Other"}
# Detector profiles serving each class, in priority order: the first is the profile
# whose clips/<profile>/ folder the app builds a species' clip and reference URLs from.
CLASS_DETECTORS = {
    "bird":   ("birds", "perch", "birdnet3"),
    "frog":   ("frogs", "perch", "birdnet3"),
    "mammal": ("perch", "birdnet3"),
    "other":  ("perch", "birdnet3"),
}


def species_class_path() -> Path:
    """CSV of the taxonomic class (a CLASSES value) for each scientific name."""
    return PERCH_TABLES / "species_class.csv"


def species_common_path() -> Path:
    """species_common.csv: common names by scientific name, written by step10 and step06."""
    return PERCH_TABLES / "species_common.csv"


def species_common_overrides_path() -> Path:
    """Curated common-name corrections, applied over species_common.csv."""
    return MODELS / "perch" / "common_overrides.csv"


def name_aliases_path() -> Path:
    """Curated Perch names mapped to the names Xeno-canto, GBIF and ALA index the species under."""
    return MODELS / "perch" / "name_aliases.csv"


def synonyms_path() -> Path:
    """Curated scientific-name synonyms, each mapped to its canonical name."""
    return MODELS / "perch" / "synonyms.csv"


def reference_rejects_path() -> Path:
    """Curated keep and reject verdicts on reference recordings."""
    return PERCH_TABLES / "reference_rejects.csv"


def advisories_path() -> Path:
    """Curated advisories ("what this likely is") for known confusion pairs, by canonical
    scientific name."""
    return PERCH_TABLES / "advisories.csv"


def profile_path(site: str) -> Path:
    """profiles/<site>.toml under PROFILES_DIR, else the shipped one beside the code (only
    the example site ships). The path is returned whether or not either exists."""
    local = PROFILES_DIR / f"{site}.toml"
    return local if local.exists() else ROOT / "profiles" / f"{site}.toml"


def site_exclusions(site: str) -> set[str]:
    """Scientific names excluded at *site*, from `[exclude] species` in profiles/<site>.toml."""
    path = profile_path(site)
    if not path.exists():
        return set()
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    return set(data.get("exclude", {}).get("species", []))


# ---------------------------------------------------------------------------
# Recording sources
# ---------------------------------------------------------------------------
# How each source's audio was captured. `filename_tz` says whether a filename's time is in
# the WAV comment's offset or local clock time. Only `effort_comparable` sources, sampled
# on a schedule, enter per-recording-hour rates.
SOURCE_TYPES = {
    "audiomoth": {
        "sampling": "scheduled",
        "effort_comparable": True,
        "filename_tz": "from-comment",
        "audio_glob": "*.wav",
    },
    "wildlife-camera": {        # motion-triggered; audio extracted from video
        "sampling": "triggered",
        "effort_comparable": False,
        "filename_tz": "local",
        "audio_glob": "*.wav",
    },
    "ad-hoc": {                 # one-off phone or handheld recordings
        "sampling": "opportunistic",
        "effort_comparable": False,
        "filename_tz": "local",
        "audio_glob": "*.wav",
    },
}
DEFAULT_SOURCE = "audiomoth"


def get_source(dep: dict) -> dict:
    """Return the SOURCE_TYPES entry for a deployment (defaults to audiomoth)."""
    return SOURCE_TYPES[dep.get("source", DEFAULT_SOURCE)]

# The site's own towns and deployments, an optional file left out of the published archive.
# Its name is also in .gitattributes, webapp/Dockerfile and make_bundle.OPTIONAL_CONTEXT_FILES.
# EXAMPLE_REGISTRY is the published file an adopter copies to it.
LOCAL_REGISTRY = LOCAL / "deployments.local.toml"
EXAMPLE_REGISTRY = ROOT / "deployments.example.toml"


def _registry_file() -> Path:
    return LOCAL_REGISTRY if LOCAL_REGISTRY.exists() else EXAMPLE_REGISTRY


def _read_registry(path: Path) -> tuple[dict, list[dict]]:
    """The `[towns]` table and the `[[deployment]]` entries of a registry file."""
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    towns = {site: (lat, lon) for site, (lat, lon) in data.get("towns", {}).items()}
    return towns, data.get("deployment", [])


# Approximate town-centre coordinates, the fallback lat/lon for a deployment given none.
# location.resolve_location() never accepts them as a real location.
TOWN_COORDS, _REGISTRY_ENTRIES = _read_registry(_registry_file())

# ---------------------------------------------------------------------------
# Deployment registry
# ---------------------------------------------------------------------------
# One entry per deployment folder, with `path` relative to DATA. lat/lon here are the town
# fallback unless coords_placeholder=False. The real location comes from the folder.
def _deployment(site, location, path, lat=None, lon=None, notes="",
                coords_placeholder=True, skip=False, source=DEFAULT_SOURCE, tz=None,
                frog_skip=False):
    if source not in SOURCE_TYPES:
        raise ValueError(f"unknown source {source!r}; choose from {list(SOURCE_TYPES)}")
    if lat is None or lon is None:
        # Town centre when known, else None: the location gate (location.require_locations)
        # prompts or errors for a missing location.
        lat, lon = TOWN_COORDS.get(site, (None, None))
    return {
        "id": f"{site}/{location}",
        "site": site,
        "location": location,
        "path": path,
        "source": source,
        "lat": lat,
        "lon": lon,
        "coords_placeholder": coords_placeholder,
        "skip": skip,        # True excludes the deployment from processing
        "frog_skip": frog_skip,   # True leaves it out of the frogs profile only
        "tz": tz,            # IANA zone that overrides the one derived from lat/lon
        "notes": notes,
    }


@functools.lru_cache(maxsize=None)
def _tz_for_coords(lat: float, lon: float) -> str | None:
    """IANA timezone name at a coordinate, or None when timezonefinder is not installed or
    the point has no zone. The import stays inside the function because the webapp
    container does not install timezonefinder."""
    try:
        from timezonefinder import TimezoneFinder
    except ImportError:
        return None
    global _TF
    if _TF is None:
        _TF = TimezoneFinder()
    return _TF.timezone_at(lat=lat, lng=lon)


_TF = None


def deployment_tz(dep: dict) -> ZoneInfo:
    """The deployment's local timezone, DST-aware: dep['tz'] if set, else derived from its
    lat/lon (timezonefinder), else LOCAL_TZ."""
    name = dep.get("tz")
    if not name and dep.get("lat") is not None and dep.get("lon") is not None:
        name = _tz_for_coords(dep["lat"], dep["lon"])
    return ZoneInfo(name or LOCAL_TZ)


def tz_is_fallback(dep: dict) -> bool:
    """Whether deployment_tz() falls back to LOCAL_TZ for *dep*, which has no tz and no zone
    found from its coordinates."""
    if dep.get("tz"):
        return False
    if dep.get("lat") is None or dep.get("lon") is None:
        return True
    return _tz_for_coords(dep["lat"], dep["lon"]) is None


def _from_registry(entry: dict) -> dict:
    """The DEPLOYMENTS entry for one `[[deployment]]` table of the registry file. A key that
    is not a _deployment() argument raises TypeError when config is imported."""
    entry = dict(entry)
    site, location = entry.pop("site"), entry.pop("location")
    return _deployment(site, location, entry.pop("path", f"{site}/{location}"), **entry)


DEPLOYMENTS = [_from_registry(e) for e in _REGISTRY_ENTRIES]
FROG_SKIP_DEPLOYMENTS = frog_skip_ids(DEPLOYMENTS)

# The deployment `step02_run_birdnet.py --pilot` runs, the first [[deployment]] in the registry.
PILOT_ID = DEPLOYMENTS[0]["id"] if DEPLOYMENTS else None


def get_deployment(dep_id: str) -> dict:
    for d in DEPLOYMENTS:
        if d["id"] == dep_id:
            return d
    raise KeyError(f"unknown deployment id: {dep_id}")


_log = logging.getLogger(__name__)
_UNKNOWN_LOGGED: set[str] = set()


def find_deployment(dep_id: str) -> dict | None:
    """The registered deployment for *dep_id*, or None for an unknown id.
    An unknown id is logged as a warning once per process."""
    try:
        return get_deployment(dep_id)
    except KeyError:
        if dep_id not in _UNKNOWN_LOGGED:
            _UNKNOWN_LOGGED.add(dep_id)
            _log.warning("unknown deployment id %r: not in config.DEPLOYMENTS", dep_id)
        return None


def deployment_audio_dir(dep: dict) -> Path:
    return DATA / dep["path"]


# ---------------------------------------------------------------------------
# Profile-aware output paths
# ---------------------------------------------------------------------------
def results_dir(profile: str = DEFAULT_PROFILE) -> Path:
    return RESULTS / profile


def raw_dir(profile: str = DEFAULT_PROFILE) -> Path:
    return results_dir(profile) / "raw"


def db_path(profile: str = DEFAULT_PROFILE) -> Path:
    return results_dir(profile) / "detections.sqlite"


def detections_csv(profile: str = DEFAULT_PROFILE) -> Path:
    return results_dir(profile) / "detections.csv"


def clips_dir(profile: str = DEFAULT_PROFILE) -> Path:
    return CLIPS / profile


def reports_dir(profile: str = DEFAULT_PROFILE) -> Path:
    return REPORTS / profile


def raw_out_dir(dep: dict, profile: str = DEFAULT_PROFILE) -> Path:
    return raw_dir(profile) / dep["site"] / dep["location"]
