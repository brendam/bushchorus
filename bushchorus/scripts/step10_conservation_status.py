#!/usr/bin/env python
"""Conservation status per detected species from the Atlas of Living Australia: the
national EPBC list and, with ALA_REGION set, that state's list.

Writes reports/<profile>/conservation_status.csv, which the review app reads for the
species-page badge. The CSV is also the cache: a run fetches only species without a row,
unless --refresh or --species is given. The same ALA lookup fills species_common.csv for a
species with no usable common name. The step runs only when COUNTRY_CODE is AU or
ALA_REGION is set.

Usage:
  python step10_conservation_status.py                  # birds, new species only
  python step10_conservation_status.py --profile frogs
  python step10_conservation_status.py --refresh        # re-fetch every species
  python step10_conservation_status.py --species "<scientific name>"
"""
from __future__ import annotations

import argparse
import csv
import sqlite3
import sys
import time
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import config
import netfetch
from taxonomy import (
    load_aliases,
    merge_common_lookup,
    needs_common,
    read_common_lookup,
    resolve_search_name,
    write_common_lookup,
)
from user_agent import UA

BIE = "https://bie-ws.ala.org.au/ws"
NAME_MATCH = "https://namematching-ws.ala.org.au/api/search"
SPECIES_PAGE = "https://bie.ala.org.au/species/"   # ALA species page for a taxon guid
FIELDS = ["common_name", "scientific_name", "epbc", "region", "region_status", "source_url"]


def get_json(url: str, retries: int = 3):
    return netfetch.get_json(url, headers=UA, retries=retries)


def ala_status(scientific_name: str) -> dict | None:
    """ALA's EPBC and ALA_REGION statuses, common name and species page for *scientific_name*.
    None when ALA's name matching finds no such species, or only a higher taxon."""
    m = get_json(f"{NAME_MATCH}?" + urllib.parse.urlencode({"q": scientific_name})) or {}
    guid = m.get("taxonConceptID")
    if not guid or m.get("matchType") == "higherMatch":
        return None
    page = urllib.parse.quote(guid, safe="")
    sp = get_json(f"{BIE}/species/{page}") or {}
    cs = sp.get("conservationStatuses") or {}
    return {
        "epbc": (cs.get("AUS") or {}).get("status", "").strip(),
        "region_status": ((cs.get(config.ALA_REGION) or {}).get("status", "").strip()
                          if config.ALA_REGION else ""),
        "common": (sp.get("commonNameSingle") or m.get("vernacularName") or "").strip(),
        "source_url": SPECIES_PAGE + page,
    }


def read_status_cache(path: Path) -> dict[str, dict]:
    """Rows of an earlier conservation_status.csv at *path*, by scientific name."""
    if not path.exists():
        return {}
    with path.open(newline="", encoding="utf-8") as f:
        return {sci: _with_region(r) for r in csv.DictReader(f)
                if (sci := (r.get("scientific_name") or "").strip())}


def _with_region(row: dict) -> dict:
    """A cache row with a vic column, re-keyed as region VIC with region_status."""
    if "vic" not in row or "region_status" in row:
        return row
    row = dict(row)
    vic = row.pop("vic")
    return {**row, "region": "VIC", "region_status": vic}


def needs_status_fetch(scientific_name: str, cache: dict[str, dict],
                       *, refresh: bool, force: str) -> bool:
    """True when this species' status must be fetched from ALA. *force* is the
    lower-cased --species value, "" when none was given."""
    return refresh or scientific_name.lower() == force or scientific_name not in cache


def status_row(scientific_name: str, common_name: str, st: dict | None, existing: dict[str, dict],
               refetch: bool) -> dict | None:
    """The CSV row for a species: the fetched status on a refetch, else its cached row.
    A failed fetch falls back to the cached row."""
    if refetch and st is not None:
        return {"common_name": common_name, "scientific_name": scientific_name, "epbc": st["epbc"],
                "region": config.ALA_REGION, "region_status": st["region_status"],
                "source_url": st["source_url"]}
    if scientific_name in existing:
        return dict(existing[scientific_name], common_name=common_name)
    return None


def main():
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--profile", default=config.DEFAULT_PROFILE,
                    choices=list(config.PROFILES))
    ap.add_argument("--refresh", action="store_true",
                    help="re-fetch every species (default: only species not in the CSV)")
    ap.add_argument("--species", help="force re-fetch just this scientific name")
    args = ap.parse_args()

    if config.COUNTRY_CODE != "AU" and not config.ALA_REGION:
        print("ALA covers Australia only; conservation status skipped "
              "(BUSHCHORUS_COUNTRY_CODE=AU or BUSHCHORUS_ALA_REGION runs it)")
        return

    db_path = config.db_path(args.profile)
    if not db_path.exists():
        sys.exit(f"No {db_path} — run step03_aggregate.py --profile {args.profile} first.")
    con = sqlite3.connect(db_path)
    species = con.execute(
        "SELECT DISTINCT scientific_name, common_name FROM detections "
        "ORDER BY common_name").fetchall()

    out = config.reports_dir(args.profile) / "conservation_status.csv"
    existing = read_status_cache(out)
    common_path = config.species_common_path()
    common_lookup = read_common_lookup(common_path)
    aliases = load_aliases(config.name_aliases_path())
    synonyms = load_aliases(config.synonyms_path())
    resolved_common: dict[str, str] = {}
    force = (args.species or "").lower()
    lists = f"{config.ALA_REGION} + EPBC" if config.ALA_REGION else "EPBC"
    print(f"{len(species)} species; conservation status from ALA ({lists})"
          f"{' — REFRESH all' if args.refresh else ' — new species only'}\n")

    rows, fetched, kept, listed, failed, unmatched = [], 0, 0, 0, 0, 0
    for sci, common in species:
        refetch = needs_status_fetch(sci, existing, refresh=args.refresh, force=force)
        # ALA is also called to fill species_common.csv for a species with no common name.
        want_common = needs_common(common, sci) and (args.refresh or sci not in common_lookup)
        st = None
        no_match = False
        if refetch or want_common:
            try:
                names = (resolve_search_name(sci, aliases), sci, resolve_search_name(sci, synonyms))
                st = next((found for name in dict.fromkeys(names)
                           if (found := ala_status(name)) is not None), None)
                no_match = st is None
            except Exception as e:
                print(f"  ✗ {common:30} ERROR: {e}")
            time.sleep(0.3)
        if refetch and no_match:
            unmatched += 1
            print(f"  ? {common:30} no species of this name in ALA")
            continue
        row = status_row(sci, common, st, existing, refetch)
        if want_common and st and st.get("common"):
            resolved_common[sci] = st["common"]
        if row is None:
            # The fetch failed and the species has no cached row: no row, so the next run
            # fetches it again.
            failed += 1
            continue
        if refetch and st is not None:
            fetched += 1
        else:
            # The cached row, also when its refetch failed.
            kept += 1
        rows.append(row)
        shown = row.get("region_status") or row.get("epbc")
        if shown:
            listed += 1
            tag = row.get("region") if row.get("region_status") else "EPBC"
            print(f"  ● {common:30} {shown} ({tag})"
                  f"{'' if refetch and st is not None else '  (cached)'}")
        elif refetch and st is not None:
            print(f"  · {common:30} not listed")

    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    print(f"\nfetched {fetched}, kept {kept} cached, {failed} not fetched, "
          f"{unmatched} not matched; "
          f"{listed}/{len(species)} listed — wrote {out}")

    if resolved_common:
        merged = merge_common_lookup(common_lookup, resolved_common)
        write_common_lookup(common_path, merged)
        print(f"resolved {len(resolved_common)} common name(s) "
              f"-> {common_path} ({len(merged)} total)")
        for sci, cn in sorted(resolved_common.items()):
            print(f"    {cn:28} {sci}")


if __name__ == "__main__":
    main()
