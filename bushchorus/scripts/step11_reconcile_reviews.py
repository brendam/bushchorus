#!/usr/bin/env python
"""Review verdicts and reference-clip folders left without a detection in their store.

A verdict is orphaned when a rebuild by step03_aggregate leaves its profile's store with no
detection of the same deployment_id, file, start_ms and scientific_name. A matched verdict
whose confidence moved by more than CONF_TOLERANCE is drifted. A reference-clip folder is
orphaned when the store has no detection of its species. The script also prints the
exclusions in profiles/<site>.toml and warns when a species_summary.csv is older than its
store. Every store is opened read-only.

Usage:
  python step11_reconcile_reviews.py                    # newest snapshot or the app's store
  python step11_reconcile_reviews.py --profile perch
  python step11_reconcile_reviews.py --reviews /path/to/reviews.sqlite
  python step11_reconcile_reviews.py --list             # every orphaned and drifted detection
"""
from __future__ import annotations

import argparse
import os
import re
import sqlite3
import sys
import tomllib
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import config
import references

sys.path.insert(0, str(Path(__file__).resolve().parent))
import detstore
import staleness

# The largest difference between a review's confidence and its detection's not reported as
# drift. perch_infer writes confidence rounded to four decimal places.
CONF_TOLERANCE = 1e-4

def default_backup_dir() -> Path | None:
    """The reviews snapshot directory, `$BUSHCHORUS_NAS_DEPLOY/backups`, or None when unset."""
    v = os.environ.get("BUSHCHORUS_NAS_DEPLOY", "").strip()
    return Path(v).expanduser() / "backups" if v else None


def _connect_ro(path: Path) -> sqlite3.Connection:
    """Read-only connection to the SQLite file at *path*."""
    con = detstore.connect_ro(path)
    con.row_factory = sqlite3.Row
    return con


def newest_snapshot(backup_dir: Path | None) -> Path | None:
    """The newest reviews-*.sqlite snapshot in *backup_dir*, or None when there is none.
    Ranked by the date in the file name before modification time: a restored copy
    carries a new mtime."""
    if backup_dir is None or not backup_dir.exists():
        return None

    def key(p: Path) -> tuple[str, float]:
        m = re.search(r"\d{4}-\d{2}-\d{2}", p.name)
        return (m.group(0) if m else "", p.stat().st_mtime)
    snaps = sorted(backup_dir.glob("reviews-*.sqlite"), key=key, reverse=True)
    return snaps[0] if snaps else None


def resolve_reviews_db(reviews: Path | None, backup_dir: Path | None) -> Path:
    """The review store to read: *reviews*, else the newest snapshot in *backup_dir*,
    else settings.REVIEWS_DB. Calls sys.exit when the chosen source is missing, with status
    0 when it is settings.REVIEWS_DB. An empty or unreachable *backup_dir* exits without
    trying settings.REVIEWS_DB."""
    if reviews is not None:
        if not reviews.exists():
            sys.exit(f"reviews DB not found: {reviews}")
        return reviews
    if backup_dir is not None:
        snap = newest_snapshot(backup_dir)
        if snap is None:
            sys.exit(f"No reviews-*.sqlite snapshot in {backup_dir}; pass --reviews, or "
                     "check that the directory is reachable.")
        return snap
    from webapp import settings
    if settings.REVIEWS_DB.exists():
        return settings.REVIEWS_DB
    print(f"No review store at {settings.REVIEWS_DB} yet, so there are no verdicts to "
          "reconcile. The review app creates it when it first starts. To read a store kept "
          "elsewhere, pass --reviews or set BUSHCHORUS_REVIEW_DIR.")
    sys.exit(0)


def _store_keys(store: Path) -> dict[tuple, float]:
    """Each detection's confidence in *store*, keyed by deployment_id, file, start_ms and
    scientific_name as reconcile() builds a review's key."""
    con = _connect_ro(store)
    try:
        rows = con.execute(
            "SELECT deployment_id, file, start_s, scientific_name, confidence "
            "FROM detections").fetchall()
    finally:
        con.close()
    return {(r["deployment_id"], r["file"], round(r["start_s"] * 1000),
             r["scientific_name"]): r["confidence"] for r in rows}


def applied_exclusions(sites: list[str], root: Path | None = None) -> dict[str, list[str]]:
    """The species excluded at aggregation for each site, from profiles/<site>.toml.
    *root* replaces config.profile_path()'s lookup with <root>/profiles/."""
    out: dict[str, list[str]] = {}
    for site in sites:
        path = root / "profiles" / f"{site}.toml" if root else config.profile_path(site)
        if not path.exists():
            out[site] = []
            continue
        data = tomllib.loads(path.read_text(encoding="utf-8"))
        out[site] = sorted(data.get("exclude", {}).get("species", []))
    return out


def reconcile(reviews_db: Path, stores: dict[str, Path],
              only: set[str] | None = None) -> dict:
    """Match the reviewed verdicts in *reviews_db* to the detection stores in *stores*;
    *only* drops every other profile's verdicts, which otherwise count as unchecked."""
    con = _connect_ro(reviews_db)
    try:
        rows = con.execute(
            "SELECT profile, deployment_id, file, start_ms, scientific_name, "
            "       common_name, confidence, verdict, reviewer_id, updated_at "
            "FROM review WHERE verdict != 'not-reviewed'").fetchall()
    finally:
        con.close()
    if only is not None:
        rows = [r for r in rows if r["profile"] in only]

    by_profile: dict[str, list] = {}
    for r in rows:
        by_profile.setdefault(r["profile"], []).append(r)

    profiles: dict[str, dict] = {}
    for profile, store in stores.items():
        prof_rows = by_profile.get(profile, [])
        entry = {"reviewed": len(prof_rows), "matched": 0, "unchecked": 0,
                 "orphaned": [], "drifted": [], "orphaned_by_species": {},
                 "store_available": Path(store).exists()}
        if not entry["store_available"]:
            entry["unchecked"] = len(prof_rows)
            profiles[profile] = entry
            continue

        keys = _store_keys(Path(store))
        orphan_species: Counter = Counter()
        for r in prof_rows:
            key = (r["deployment_id"], r["file"], r["start_ms"], r["scientific_name"])
            if key not in keys:
                orphan_species[r["scientific_name"]] += 1
                entry["orphaned"].append({
                    "deployment_id": r["deployment_id"], "file": r["file"],
                    "start_ms": r["start_ms"], "scientific_name": r["scientific_name"],
                    "common_name": r["common_name"], "verdict": r["verdict"],
                    "reviewer_id": r["reviewer_id"], "updated_at": r["updated_at"]})
                continue
            entry["matched"] += 1
            store_conf, rev_conf = keys[key], r["confidence"]
            if (rev_conf is not None and store_conf is not None
                    and abs(store_conf - rev_conf) > CONF_TOLERANCE):
                entry["drifted"].append({
                    "deployment_id": r["deployment_id"], "file": r["file"],
                    "start_ms": r["start_ms"], "scientific_name": r["scientific_name"],
                    "verdict": r["verdict"], "reviewed_confidence": rev_conf,
                    "store_confidence": store_conf})
        entry["orphaned_by_species"] = dict(orphan_species.most_common())
        profiles[profile] = entry

    # A profile with verdicts and no entry in *stores* counts every verdict as unchecked.
    for profile, prof_rows in by_profile.items():
        if profile not in profiles:
            profiles[profile] = {
                "reviewed": len(prof_rows), "matched": 0,
                "unchecked": len(prof_rows), "orphaned": [], "drifted": [],
                "orphaned_by_species": {}, "store_available": False}

    totals = {k: sum(p[k] for p in profiles.values())
              for k in ("reviewed", "matched", "unchecked")}
    totals["orphaned"] = sum(len(p["orphaned"]) for p in profiles.values())
    totals["drifted"] = sum(len(p["drifted"]) for p in profiles.values())
    return {"profiles": profiles, "totals": totals,
            "reviews_db": str(reviews_db)}


def reconcile_assets(trees: dict[str, tuple[Path, Path]],
                     exclusions: set[str] | None = None) -> dict:
    """The reference-clip folders holding audio for a species the profile's store has no
    detection of. *exclusions* only labels an orphan's cause."""
    exclusions = exclusions or set()
    profiles: dict[str, dict] = {}
    for profile, (store, clips_root) in trees.items():
        store, clips_root = Path(store), Path(clips_root)
        entry = {"orphans": [], "store_available": store.exists(),
                 "clips_available": clips_root.exists(),
                 "species_folders": 0}
        if not entry["store_available"] or not entry["clips_available"]:
            # A profile with no store or no clips root is recorded with no orphans.
            profiles[profile] = entry
            continue

        # Species folders are named references.safe(scientific_name), so compare in that form.
        detected_slugs = {references.safe(n) for n in detstore.store_species(store)}
        excluded_by_slug = {references.safe(n): n for n in exclusions}
        for folder in sorted(p for p in clips_root.iterdir() if p.is_dir()):
            entry["species_folders"] += 1
            if folder.name in detected_slugs:
                continue
            audio = references.reference_audio(folder)
            if not audio:
                continue
            entry["orphans"].append({
                "slug": folder.name,
                "scientific_name": excluded_by_slug.get(folder.name,
                                                        folder.name.replace("_", " ")),
                "n_clips": len(audio),
                "excluded": folder.name in excluded_by_slug,
                "path": str(folder),
                "clips": [p.name for p in audio]})
        profiles[profile] = entry

    totals = {
        "orphan_species": sum(len(p["orphans"]) for p in profiles.values()),
        "orphan_clips": sum(o["n_clips"] for p in profiles.values()
                            for o in p["orphans"])}
    return {"profiles": profiles, "totals": totals}


def _report_assets(out: dict) -> None:
    t = out["totals"]
    print(f"\n{'=' * 60}\nreference-clip assets vs the detection store")
    unchecked = [name for name, p in sorted(out["profiles"].items())
                 if not (p["store_available"] and p["clips_available"])]
    for name in unchecked:
        p = out["profiles"][name]
        missing = "store" if not p["store_available"] else "clips root"
        print(f"   profile '{name}': unchecked (no {missing})")
    if not t["orphan_species"]:
        if len(unchecked) < len(out["profiles"]):
            print("   no orphaned reference clips in the checked profiles.")
        return
    print(f"   {t['orphan_species']} species folder(s), {t['orphan_clips']} "
          "reference clip(s) for species the store no longer holds:")
    for profile, p in sorted(out["profiles"].items()):
        if not p["orphans"]:
            continue
        print(f"\n   profile '{profile}' ({p['species_folders']} species folders):")
        for o in p["orphans"]:
            why = "excluded" if o["excluded"] else "not detected"
            print(f"      {o['n_clips']:>2} clip(s)  {o['scientific_name']:<32} "
                  f"({why})")
    print("\n   REPORTED, NOT DELETED. An exclusion is reversible and re-fetching costs "
          "metered API\n   calls, so archive rather than remove. Excluded species have "
          "no page in the review\n   app, so this report is the only place they show.")


def _report(out: dict, show_list: bool) -> None:
    t = out["totals"]
    print(f"reviews source: {out['reviews_db']}\n")
    print(f"{'profile':<10} {'reviewed':>9} {'matched':>8} {'orphaned':>9} "
          f"{'drifted':>8} {'unchecked':>10}")
    print("-" * 60)
    for name, p in sorted(out["profiles"].items()):
        flag = "" if p["store_available"] else "   (no store)"
        print(f"{name:<10} {p['reviewed']:>9,} {p['matched']:>8,} "
              f"{len(p['orphaned']):>9,} {len(p['drifted']):>8,} "
              f"{p['unchecked']:>10,}{flag}")
    print("-" * 60)
    print(f"{'TOTAL':<10} {t['reviewed']:>9,} {t['matched']:>8,} "
          f"{t['orphaned']:>9,} {t['drifted']:>8,} {t['unchecked']:>10,}")

    for name, p in sorted(out["profiles"].items()):
        if p["orphaned_by_species"]:
            print(f"\norphaned verdicts in '{name}' by species "
                  "(detection gone from the store — verdict retained):")
            for sp, n in p["orphaned_by_species"].items():
                print(f"   {n:>6,}  {sp}")
        if p["drifted"]:
            print(f"\nconfidence drift in '{name}': {len(p['drifted']):,} "
                  "reviewed detections re-scored by the rebuild")
        if show_list:
            for o in p["orphaned"]:
                print(f"   ORPHAN {name} {o['deployment_id']} {o['file']} "
                      f"@{o['start_ms']}ms {o['scientific_name']} [{o['verdict']}]")
            for d in p["drifted"]:
                print(f"   DRIFT  {name} {d['deployment_id']} {d['file']} "
                      f"@{d['start_ms']}ms {d['scientific_name']} "
                      f"{d['reviewed_confidence']} -> {d['store_confidence']}")

    sites = sorted({d["site"] for d in config.DEPLOYMENTS if not d.get("skip")})
    applied = applied_exclusions(sites)
    print("\nexclusions applied at aggregation (profiles/<site>.toml):")
    for site, species in applied.items():
        if species:
            print(f"   {site}: {len(species)} species")
            for sp in species:
                print(f"      {sp}")
        else:
            print(f"   {site}: none")

    if t["orphaned"]:
        print("\nOrphaned verdicts are KEPT — they are the record that a human verified "
              "those detections. Re-check after any exclusion, threshold or model change.")
    if t["unchecked"]:
        print("\nSome profiles had no readable store, so their verdicts were NOT "
              "checked (counted as unchecked, not orphaned). Build/ship the store, "
              "then re-run.")


def main() -> None:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--reviews", type=Path,
                    help="reviews.sqlite (default: the newest snapshot in --backup-dir, "
                         "else the app's own store)")
    ap.add_argument("--backup-dir", type=Path, default=default_backup_dir(),
                    help="dir of reviews-*.sqlite snapshots "
                         "(default: $BUSHCHORUS_NAS_DEPLOY/backups)")
    ap.add_argument("--profile", action="append",
                    help="limit to this profile (repeatable)")
    ap.add_argument("--list", action="store_true", dest="show_list",
                    help="print every orphaned/drifted detection, not just totals")
    args = ap.parse_args()

    reviews_db = resolve_reviews_db(args.reviews, args.backup_dir)

    names = args.profile or list(config.PROFILES)
    stores = {p: config.db_path(p) for p in names}
    _report(reconcile(Path(reviews_db), stores,
                      only=set(names) if args.profile else None), args.show_list)

    # An orphan is labelled excluded when any site's profile excludes its species.
    sites = sorted({d["site"] for d in config.DEPLOYMENTS if not d.get("skip")})
    excluded = {sp for names_ in applied_exclusions(sites).values() for sp in names_}
    trees = {p: (config.db_path(p), config.clips_dir(p)) for p in names}
    _report_assets(reconcile_assets(trees, exclusions=excluded))

    print(f"\n{'=' * 60}\nderived reports vs the detection store")
    checks = staleness.check_profiles(names)
    if not staleness.print_warnings(checks):
        print("   every profile's species_summary.csv is at least as new as its "
              "store.")


if __name__ == "__main__":
    main()
