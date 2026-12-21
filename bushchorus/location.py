"""
location.py — a deployment's real location, for its timezone, BirdNET's range filter and
the Perch list builds.

resolve_location() takes the first of: the first WAV's GUANO `Loc Position`, the folder's
DEPLOYMENT.txt sidecar, and real GPS on the config entry (coords_placeholder False). The
tracked DEPLOYMENT.txt holds coarse coordinates, and a git-ignored DEPLOYMENT.private.txt
beside it overrides them with precise ones.

require_locations() is the gate before processing. It prompts for a missing location and
writes DEPLOYMENT.txt, or raises MissingLocationError.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

from guano import GuanoFile


@dataclass
class Location:
    lat: float
    lon: float
    tz: str | None        # explicit IANA zone override (sidecar/config), else None
    source: str           # 'guano' | 'sidecar' | 'config'


# Warn when the GUANO location is more than this far from the DEPLOYMENT.txt one.
LOCATION_DISCREPANCY_M = 250


def _distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Approximate great-circle distance in metres, by the equirectangular approximation."""
    r = 6_371_000.0
    x = math.radians(lon2 - lon1) * math.cos(math.radians(lat1 + lat2) / 2)
    y = math.radians(lat2 - lat1)
    return r * math.hypot(x, y)


def read_guano_location(wav_path) -> tuple[float, float] | None:
    """The WAV's GUANO `Loc Position` (WGS84); None when the file has no GUANO location
    or is not a readable WAV."""
    try:
        pos = GuanoFile(str(wav_path)).get("Loc Position")
    except Exception:
        return None
    if not pos or len(pos) < 2:
        return None
    try:
        return float(pos[0]), float(pos[1])
    except (TypeError, ValueError):
        return None


def _read_sidecar_fields(p: Path) -> dict[str, str]:
    """A sidecar file's `key: value` lines as a dict with lowercased keys; `#` comments
    ignored, missing file empty."""
    fields: dict[str, str] = {}
    if not p.exists():
        return fields
    for raw in p.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or ":" not in line:
            continue
        key, _, val = line.partition(":")
        val = val.split("#", 1)[0].strip()
        fields[key.strip().lower()] = val
    return fields


def parse_deployment_sidecar(folder) -> dict | None:
    """A deployment folder's location as `lat`, `lon` and `tz`, from DEPLOYMENT.txt with
    DEPLOYMENT.private.txt overlaid. None without a valid coordinate."""
    folder = Path(folder)
    fields = _read_sidecar_fields(folder / "DEPLOYMENT.txt")
    private = _read_sidecar_fields(folder / "DEPLOYMENT.private.txt")
    if private.get("latitude") and private.get("longitude"):
        fields.update(private)                    # precise coords (and anything else)
    else:                                         # the private file's other fields only
        fields.update({k: v for k, v in private.items()
                       if k not in ("latitude", "longitude")})
    lat, lon = fields.get("latitude", ""), fields.get("longitude", "")
    if not lat or not lon:
        return None
    try:
        lat_f, lon_f = float(lat), float(lon)
    except ValueError:
        return None
    return {"lat": lat_f, "lon": lon_f, "tz": fields.get("timezone") or None}


def _first_wav(audio_dir) -> Path | None:
    d = Path(audio_dir)
    if not d.is_dir():
        return None
    for p in sorted(d.iterdir()):
        if p.is_file() and p.suffix.lower() == ".wav":
            return p
    return None


def resolve_location(dep: dict, audio_dir=None, warn=None) -> Location | None:
    """A deployment's location from GUANO, then DEPLOYMENT.txt, then real GPS on the config
    entry, or None. *warn* is called when the GUANO and DEPLOYMENT.txt locations are more
    than LOCATION_DISCREPANCY_M apart."""
    if audio_dir is not None:
        wav = _first_wav(audio_dir)
        guano = read_guano_location(wav) if wav is not None else None
        side = parse_deployment_sidecar(audio_dir)
        if guano is not None:
            if side is not None and warn is not None:
                d = _distance_m(guano[0], guano[1], side["lat"], side["lon"])
                if d > LOCATION_DISCREPANCY_M:
                    warn(f"the position in the recordings {guano[0]:.6f},{guano[1]:.6f} is "
                         f"{d:.0f} m from the DEPLOYMENT.txt position {side['lat']:.6f},"
                         f"{side['lon']:.6f} — using the recordings'; check which is right.")
            return Location(guano[0], guano[1], None, "guano")
        if side is not None:
            return Location(side["lat"], side["lon"], side["tz"], "sidecar")
    # The config entry, unless its coordinates are the town placeholder.
    if not dep.get("coords_placeholder", False) \
            and dep.get("lat") is not None and dep.get("lon") is not None:
        try:
            return Location(float(dep["lat"]), float(dep["lon"]),
                            dep.get("tz"), "config")
        except (TypeError, ValueError):
            return None
    return None


class MissingLocationError(Exception):
    """A deployment has no resolvable location, and the run is not interactive so it could
    not be prompted for."""


def write_deployment_sidecar(folder, lat: float, lon: float,
                             tz: str | None = None, notes: str = "") -> Path:
    """Write `<folder>/DEPLOYMENT.txt` in the format parse_deployment_sidecar() reads,
    replacing any existing file, and return its path."""
    p = Path(folder) / "DEPLOYMENT.txt"
    lines = [
        "# Deployment metadata — NOT a device file. Hand-entered position for a",
        "# batch whose WAVs carry no position. See",
        "# docs/audiomoth-position-setting.md.",
        f"Latitude   : {lat}",
        f"Longitude  : {lon}",
        f"Timezone   : {tz or ''}",
        f"Notes      : {notes}",
        "",
    ]
    p.write_text("\n".join(lines), encoding="utf-8")
    return p


def _ask_float(prompt, label: str, log) -> float:
    """Prompt until a valid float is entered (or EOF aborts)."""
    while True:
        try:
            raw = prompt(f"  {label}: ").strip()
        except EOFError as e:
            raise MissingLocationError(f"no input for {label}") from e
        try:
            return float(raw)
        except ValueError:
            log(f"  '{raw}' is not a number — enter decimal degrees, e.g. -37.05")


def require_locations(deps, audio_dir_for, *, interactive: bool,
                      prompt=input, log=print) -> dict:
    """Every deployment's Location by deployment id, before processing. A missing location
    is prompted for and written to DEPLOYMENT.txt when *interactive*, and otherwise raises
    one MissingLocationError naming every missing deployment."""
    resolved: dict = {}
    missing: list = []
    for dep in deps:
        audio_dir = audio_dir_for(dep)
        loc = resolve_location(
            dep, audio_dir,
            warn=lambda m, _id=dep["id"]: log(f"[position] WARNING: {_id}: {m}"))
        if loc is None:
            missing.append((dep, audio_dir))
        else:
            resolved[dep["id"]] = loc

    if missing and not interactive:
        ids = ", ".join(d["id"] for d, _ in missing)
        raise MissingLocationError(
            f"no position for: {ids}. Set it with the AudioMoth Chime app so every WAV "
            f"carries it, add a DEPLOYMENT.txt to the recordings folder, or run at a "
            f"terminal to be asked for it — see docs/audiomoth-position-setting.md.")

    for dep, audio_dir in missing:                # interactive only
        log(f"[position] {dep['id']} has no position. Enter coordinates "
            f"(decimal degrees, WGS84):")
        lat = _ask_float(prompt, f"Latitude for {dep['id']}", log)
        lon = _ask_float(prompt, f"Longitude for {dep['id']}", log)
        try:
            write_deployment_sidecar(audio_dir, lat, lon,
                                     notes="entered at processing time")
            log(f"[position] wrote {Path(audio_dir) / 'DEPLOYMENT.txt'}")
        except (OSError, TypeError) as e:         # no audio folder, or it cannot be written
            log(f"[position] could not write DEPLOYMENT.txt ({e}); using for this run only")
        resolved[dep["id"]] = Location(lat, lon, None, "sidecar")

    return resolved
