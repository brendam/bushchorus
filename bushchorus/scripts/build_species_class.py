#!/usr/bin/env python
"""Map every species in the detection stores to a taxonomic class for the review web app.

Writes models/perch/species_class.csv (`scientific_name,class`). A species takes the first
class whose source holds it, in the order frog, mammal, bird, other. Frogs come from the
VicFrogNET labels and the frogs store, mammals from au_feral_canids.txt and ALA, birds from
the BirdNET label list and the birds store. ALA reptiles and unmatched names are other, and
unmatched names are printed. A species listed in class_overrides.csv takes the class given there.

Run: python scripts/build_species_class.py [--site-profile SITE | --from-deployments
     | --lat LAT --lng LNG] [--dry-run]
"""
from __future__ import annotations

import argparse
import sys
import tomllib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import config
import species_list_sources as sources
from detstore import store_species
from species_list_sources import (
    normalise_name,
    source_ala,
    source_curated,
    source_vicfrognet,
)

CLASSES = config.CLASSES
OUT_CSV = config.species_class_path()
DEFAULT_CANIDS = config.MODELS / "perch" / "au_feral_canids.txt"
DEFAULT_OVERRIDES = config.MODELS / "perch" / "class_overrides.csv"

# ALA Linnaean class to the class it fills. Birds come from the BirdNET label list.
_ALA_TAXA = {"Mammalia": "mammal", "Reptilia": "other"}
ALA_RADIUS_KM = 35


# ---------------------------------------------------------------------------
# Sources
# ---------------------------------------------------------------------------
def _birdnet_labels_path() -> Path | None:
    """Locate the bundled full BirdNET label list (Scientific_Common, one per line)."""
    try:
        import birdnet_analyzer
    except ImportError:
        return None
    base = Path(birdnet_analyzer.__file__).resolve().parent
    hits = sorted(base.glob("checkpoints/**/BirdNET_GLOBAL_*_Labels.txt"))
    return hits[0] if hits else None


def birdnet_labels(*, labels_path: Path | None = None) -> set[str]:
    """Every species in the BirdNET label list as a binomial, through normalise_name()."""
    path = Path(labels_path) if labels_path else _birdnet_labels_path()
    if not path or not path.exists():
        return set()
    names: set[str] = set()
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line:
            continue
        binom = normalise_name(line.split("_", 1)[0])  # "<sci>_<common>" -> sci
        if binom:
            names.add(binom)
    return names


# ---------------------------------------------------------------------------
# Class sets and classifier
# ---------------------------------------------------------------------------
def build_class_sets(locations, *, birds_store, frogs_store, birdnet_labels_path=None,
                     vicfrognet_labels=None, canids_path=DEFAULT_CANIDS,
                     get_json=sources._default_get_json, warn=print):
    """The (class, names) sets for classify(), in precedence order. Only the ALA queries
    use the network, through get_json."""
    frog = set(source_vicfrognet(labels_path=vicfrognet_labels)) | set(frogs_store)
    bird = birdnet_labels(labels_path=birdnet_labels_path) | set(birds_store)
    mammal = set(source_curated(canids_path)) if canids_path else set()
    other: set[str] = set()

    for (lat, lon) in locations:
        for ala_class, bucket in _ALA_TAXA.items():
            try:
                names = source_ala(lat, lon, ALA_RADIUS_KM, taxa=(ala_class,), min_count=1,
                                   get_json=get_json)
            except Exception as e:
                warn(f"  WARNING: ALA {ala_class} failed at {lat},{lon}: {e}")
                continue
            (mammal if bucket == "mammal" else other).update(names)

    return [("frog", frog), ("mammal", mammal), ("bird", bird), ("other", other)]


def load_overrides(path) -> dict[str, str]:
    """Curated class overrides from a `scientific_name,class` csv."""
    path = Path(path)
    out: dict[str, str] = {}
    if not path.exists():
        return out
    for line in path.read_text().splitlines():
        line = line.split("#", 1)[0].strip()
        if not line or line == "scientific_name,class":
            continue
        name, _, cls = line.partition(",")
        name, cls = name.strip(), cls.strip()
        if name and cls in CLASSES:
            out[name] = cls
    return out


def classify(names, class_sets, overrides=None) -> dict[str, str]:
    """Class for each name: its override, else the first class set holding it, else 'other'."""
    overrides = overrides or {}
    out: dict[str, str] = {}
    for name in names:
        if name in overrides:
            out[name] = overrides[name]
        else:
            out[name] = next((cls for cls, members in class_sets if name in members), "other")
    return out


def write_csv(path, mapping) -> None:
    """Write `scientific_name,class`, header first, rows sorted by name."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = ["scientific_name,class"]
    rows += [f"{name},{cls}" for name, cls in sorted(mapping.items())]
    path.write_text("\n".join(rows) + "\n")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def _deployment_locations() -> list[tuple[float, float]]:
    """Unique (lat, lon) over the deployment registry (coarse town fallback)."""
    seen: set[tuple[float, float]] = set()
    import location
    for dep in config.DEPLOYMENTS:
        if dep.get("skip"):
            continue
        adir = config.deployment_audio_dir(dep)
        loc = location.resolve_location(dep, adir if adir.exists() else None)
        if loc is not None:
            lat, lon = loc.lat, loc.lon
        else:
            lat, lon = config.TOWN_COORDS.get(dep["site"], (None, None))
        if lat is not None and lon is not None:
            seen.add((round(float(lat), 2), round(float(lon), 2)))
    return sorted(seen)


def _load_profile_coords(name: str) -> tuple[float, float]:
    path = config.profile_path(name)
    if not path.exists():
        raise SystemExit(f"profile not found: {path}")
    loc = tomllib.loads(path.read_text()).get("location", {})
    return (loc["lat"], loc["lon"])


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--site-profile", default="example-site")
    ap.add_argument("--from-deployments", action="store_true")
    ap.add_argument("--lat", type=float)
    ap.add_argument("--lng", type=float)
    ap.add_argument("--out", default=str(OUT_CSV))
    ap.add_argument("--dry-run", action="store_true", help="classify + print, no csv write")
    args = ap.parse_args(argv)

    if args.from_deployments:
        locations = _deployment_locations()
    elif args.lat is not None and args.lng is not None:
        locations = [(args.lat, args.lng)]
    else:
        locations = [_load_profile_coords(args.site_profile)]

    birds_store = store_species(config.db_path("birds"))
    frogs_store = store_species(config.db_path("frogs"))
    perch_store = store_species(config.db_path("perch"))
    all_names = birds_store | frogs_store | perch_store
    print(f"locations={locations}")
    print(f"store species: birds={len(birds_store)} frogs={len(frogs_store)} "
          f"perch={len(perch_store)}  union={len(all_names)}")

    class_sets = build_class_sets(locations, birds_store=birds_store, frogs_store=frogs_store)
    overrides = load_overrides(DEFAULT_OVERRIDES)
    mapping = classify(all_names, class_sets, overrides=overrides)
    if overrides:
        print(f"applied {len(overrides)} curated overrides from {DEFAULT_OVERRIDES.name}")

    counts = {c: sum(1 for v in mapping.values() if v == c) for c in CLASSES}
    print("class counts: " + "  ".join(f"{c}={counts[c]}" for c in CLASSES))
    other = sorted(n for n, c in mapping.items() if c == "other")
    if other:
        print(f"\n{len(other)} species fell to 'other' (verify / add name_aliases redirects):")
        for n in other:
            print("   ", n)

    if args.dry_run:
        print("\nDRY-RUN: no csv written")
        return
    write_csv(args.out, mapping)
    print(f"\nwrote {args.out} ({len(mapping)} species)")


if __name__ == "__main__":
    main()
