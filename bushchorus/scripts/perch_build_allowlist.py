#!/usr/bin/env python
"""Build the Perch species allowlist for a location from occurrence and species-list sources.

Perch 2.0 covers species worldwide. perch_infer.py keeps only the species in
allowlist.txt. The list is intersected with Perch's class names, and source names that
match no class go to unmatched_names.txt. The sources are in species_list_sources.py,
the settings in profiles/<site>.toml.

Usage:
  python scripts/perch_build_allowlist.py --site-profile <site>
  python scripts/perch_build_allowlist.py --lat <lat> --lng <lng> --radius 25
  python scripts/perch_build_allowlist.py --from-deployments       # union over config.DEPLOYMENTS
  python scripts/perch_build_allowlist.py --dry-run                # counts only, no model load
  python scripts/perch_build_allowlist.py --print-sources          # show resolved config and exit
"""
from __future__ import annotations

import argparse
import subprocess
import sys
import tomllib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import config
import location
import perch_infer
import species_list_sources as sources
from species_list_sources import (
    source_ala,
    source_birdnet,
    source_curated,
    source_inat,
    source_vicfrognet,
)

OUT_DIR = config.PERCH_TABLES

# Default sources when --sources and the profile's [sources] enabled are both unset:
# AU_DEFAULT_SOURCES for a profile run, GENERIC_DEFAULT_SOURCES for a --lat/--lng run.
AU_DEFAULT_SOURCES = ["ala", "birdnet", "vicfrognet", "curated"]
GENERIC_DEFAULT_SOURCES = ["inat", "birdnet"]


# ---------------------------------------------------------------------------
# Deployment locations (--from-deployments)
# ---------------------------------------------------------------------------
def deployment_coords() -> dict[tuple[float, float], list[str]]:
    """config.DEPLOYMENTS ids grouped by their (lat, lon) rounded to two decimals."""
    coords: dict[tuple[float, float], list[str]] = {}
    for dep in config.DEPLOYMENTS:
        if dep.get("skip"):
            continue
        adir = config.deployment_audio_dir(dep)
        loc = location.resolve_location(dep, adir if adir.exists() else None)
        if loc is not None:
            lat, lon = loc.lat, loc.lon
        else:
            lat, lon = config.TOWN_COORDS.get(dep["site"], (None, None))
        if lat is None or lon is None:
            print(f"  WARNING: no coords for {dep['id']} — skipped")
            continue
        key = (round(float(lat), 2), round(float(lon), 2))
        coords.setdefault(key, []).append(dep["id"])
    return coords


# ---------------------------------------------------------------------------
# Name aliases and the union of the sources
# ---------------------------------------------------------------------------
def load_aliases(path: Path | None) -> dict[str, str]:
    """Source-name to Perch-class redirects from a `source_name<TAB>perch_name` file,
    `#` starting a comment. A missing file gives {}."""
    out: dict[str, str] = {}
    if path and Path(path).exists():
        for line in Path(path).read_text(encoding="utf-8").splitlines():
            line = line.split("#", 1)[0].rstrip()
            if "\t" in line:
                a, b = line.split("\t", 1)
                if a.strip() and b.strip():
                    out[a.strip()] = b.strip()
    return out


def build_lists(locations, enabled, *, radius, min_count, sf_thresh,
                taxa, curated_path, aliases=None,
                vicfrognet_labels=None, get_json=sources._default_get_json,
                run=subprocess.run, warn=print):
    """The names from the enabled sources, and the names each source gave. Names carry the
    alias redirects and are intersected with Perch's classes in intersect_and_write(). A
    failed occurrence or BirdNET query is skipped."""
    aliases = aliases or {}
    names: set[str] = set()
    prov: dict[str, set[str]] = {}

    def add(label, found):
        found = {aliases.get(n, n) for n in found}
        prov.setdefault(label, set()).update(found)
        names.update(found)

    for (lat, lon) in locations:
        if "ala" in enabled:
            try:
                add("ala", source_ala(lat, lon, radius, taxa=taxa, min_count=min_count,
                                      get_json=get_json))
            except Exception as e:
                warn(f"  WARNING: ALA source failed at {lat},{lon}: {e}")
        if "inat" in enabled:
            try:
                add("inat", source_inat(lat, lon, radius, iconic_taxa=taxa, min_count=min_count,
                                        get_json=get_json))
            except Exception as e:
                warn(f"  WARNING: iNat source failed at {lat},{lon}: {e}")
        if "birdnet" in enabled:
            try:
                add("birdnet", source_birdnet(lat, lon, sf_thresh=sf_thresh, run=run))
            except Exception as e:
                warn(f"  WARNING: BirdNET source failed at {lat},{lon}: {e}")

    # Sources that take no position.
    if "vicfrognet" in enabled:
        add("vicfrognet", source_vicfrognet(labels_path=vicfrognet_labels))
    if "curated" in enabled and curated_path:
        add("curated", source_curated(curated_path))

    return names, prov


# ---------------------------------------------------------------------------
# Perch intersection and output files
# ---------------------------------------------------------------------------
def _write_list(path: Path, names, header: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(["# " + h for h in header] + sorted(names)) + "\n", encoding="utf-8")


def _write_unmatched(path: Path, unmatched: dict[str, list[str]]) -> None:
    lines = ["# Names from each source that matched no Perch class (alignment gaps).",
             "# Add a profiles/name_aliases.txt redirect to recover the ones worth keeping."]
    for label in sorted(unmatched):
        names = unmatched[label]
        if not names:
            continue
        lines.append(f"\n## {label} ({len(names)})")
        lines += sorted(names)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def intersect_and_write(names, prov, perch_classes, out_dir, *, meta, write=True):
    """The names intersected with Perch's classes, and each source's names that match no
    class. Writes allowlist.txt and unmatched_names.txt to *out_dir* unless *write* is
    False."""
    allow = sorted(names & perch_classes)
    unmatched = {label: sorted(found - perch_classes)
                 for label, found in prov.items() if (found - perch_classes)}
    if write:
        _write_list(out_dir / "allowlist.txt", allow,
                    ["Perch allowlist: what perch_infer.py keeps.",
                     f"{len(allow)} species.",
                     f"profile={meta.get('profile')}  sources={','.join(meta.get('enabled', []))}",
                     f"radius={meta.get('radius')}km  "
                     f"inat_min_count={meta.get('min_count')}  sf_thresh={meta.get('sf_thresh')}",
                     f"Perch classes={len(perch_classes)}.  Built by "
                     f"scripts/perch_build_allowlist.py — re-run to refresh."])
        _write_unmatched(out_dir / "unmatched_names.txt", unmatched)
    return allow, unmatched


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def _resolve_path(p: str | None) -> Path | None:
    """A profile's file path: absolute as given, else under config.LOCAL when it exists
    there, else under the code directory (where the shipped files are)."""
    if not p:
        return None
    path = Path(p)
    if path.is_absolute():
        return path
    local = config.LOCAL / path
    return local if local.exists() else config.ROOT / path


def load_profile(name: str) -> dict:
    path = config.profile_path(name)
    if not path.exists():
        raise SystemExit(f"profile not found: {path}")
    return tomllib.loads(path.read_text(encoding="utf-8"))


def _arg_or(value, default):
    return default if value is None else value


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--lat", type=float)
    ap.add_argument("--lng", type=float)
    ap.add_argument("--radius", type=float, help="occurrence radius km")
    ap.add_argument("--site-profile", default="example-site")
    ap.add_argument("--from-deployments", action="store_true",
                    help="union over config.DEPLOYMENTS")
    ap.add_argument("--sources", help="comma list overriding the profile's enabled sources")
    ap.add_argument("--inat-min-count", type=int, help="occurrence count floor")
    ap.add_argument("--sf_thresh", type=float, help="BirdNET occurrence-frequency threshold")
    ap.add_argument("--iconic-taxa",
                    help="comma list of taxa (default Aves,Amphibia,Mammalia,Reptilia)")
    ap.add_argument("--curated", help="override the curated feral file")
    ap.add_argument("--out-dir", default=str(OUT_DIR))
    ap.add_argument("--dry-run", action="store_true",
                    help="run sources + alignment, print counts, skip Perch load and writes")
    ap.add_argument("--print-sources", action="store_true",
                    help="show enabled sources, params and resolved location, then exit")
    args = ap.parse_args(argv)

    by_position = args.lat is not None and args.lng is not None
    prof = {} if by_position else load_profile(args.site_profile)
    ploc = prof.get("location", {})
    pparams = prof.get("params", {})

    # Locations: config.DEPLOYMENTS, --lat/--lng, or the profile's [location].
    if args.from_deployments:
        locations = list(deployment_coords().keys())
        profile_name = "from-deployments"
    elif args.lat is not None and args.lng is not None:
        locations = [(args.lat, args.lng)]
        profile_name = "cli"
    else:
        locations = [(ploc["lat"], ploc["lon"])]
        profile_name = args.site_profile

    radius = _arg_or(args.radius, ploc.get("radius_km", 25))

    if args.sources:
        enabled = [x.strip() for x in args.sources.split(",") if x.strip()]
    elif prof.get("sources", {}).get("enabled"):
        enabled = list(prof["sources"]["enabled"])
    elif args.lat is not None:                # a --lat/--lng run loads no profile
        enabled = list(GENERIC_DEFAULT_SOURCES)
    else:
        enabled = list(AU_DEFAULT_SOURCES)

    min_count = _arg_or(args.inat_min_count, pparams.get("inat_min_count", 2))
    sf_thresh = _arg_or(args.sf_thresh, pparams.get("sf_thresh", 0.01))
    taxa = (tuple(x.strip() for x in args.iconic_taxa.split(","))
            if args.iconic_taxa else tuple(pparams.get("iconic_taxa", sources.DEFAULT_TAXA)))
    curated_path = (_resolve_path(args.curated)
                    or _resolve_path(pparams.get("curated", "models/perch/au_feral_canids.txt")))
    aliases = load_aliases(_resolve_path(pparams.get("name_aliases", "profiles/name_aliases.txt")))
    out_dir = Path(args.out_dir)

    print(f"profile={profile_name}  locations={locations}  enabled={enabled}")
    print(f"radius={radius}km  min_count={min_count}  "
          f"sf_thresh={sf_thresh}  taxa={','.join(taxa)}")
    if args.print_sources:
        print(f"curated={curated_path}  aliases={len(aliases)}")
        return

    names, prov = build_lists(
        locations, enabled, radius=radius, min_count=min_count,
        sf_thresh=sf_thresh, taxa=taxa, curated_path=curated_path, aliases=aliases)
    for label, found in sorted(prov.items()):
        print(f"  {label}: {len(found)} names")
    print(f"union: {len(names)} names")

    # Perch's own label list is the same for every site, so its cache stays with the
    # shipped tables, not under the local/ root with the lists built from it.
    cache = config.MODELS / "perch" / "perch_classes.txt"
    if args.dry_run:
        if cache.exists():
            perch = {ln.strip() for ln in cache.read_text(encoding="utf-8").splitlines()
                     if ln.strip()}
            allow, unm = intersect_and_write(names, prov, perch, out_dir,
                                             meta={}, write=False)
            print(f"DRY-RUN ∩ Perch (cached): {len(allow)} species  "
                  f"unmatched sources={len(unm)}")
        else:
            print("DRY-RUN: skipped Perch intersection (no cached models/perch/perch_classes.txt)")
        return

    perch = set(perch_infer.load_model().classes)
    out_dir.mkdir(parents=True, exist_ok=True)
    # --dry-run reads this file in place of loading the model.
    cache.write_text("\n".join(sorted(perch)) + "\n", encoding="utf-8")
    meta = dict(profile=profile_name, enabled=enabled, radius=radius,
                min_count=min_count, sf_thresh=sf_thresh)
    allow, unm = intersect_and_write(names, prov, perch, out_dir, meta=meta)
    print(f"\nwrote {out_dir/'allowlist.txt'} ({len(allow)})")
    print(f"wrote {out_dir/'unmatched_names.txt'} ({sum(len(v) for v in unm.values())} names "
          f"across {len(unm)} sources)")


if __name__ == "__main__":
    main()
