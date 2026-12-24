#!/usr/bin/env python
"""Merge a profile's per-WAV result CSVs into its detections store.

Reads every `*.results.csv` under results/<profile>/raw/ and rebuilds
results/<profile>/detections.sqlite and detections.csv from them on each run. A
detection's time is its file's start time from the AudioMoth filename plus the in-file
offset, in the deployment's local time zone. Rows under the store confidence floor and
species the site excludes are dropped.
"""
from __future__ import annotations

import argparse
import csv
import io
import re
import sys
from datetime import timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import config
import location

sys.path.insert(0, str(Path(__file__).resolve().parent))
import am_meta
import detstore
import fsutil


def write_detections_csv(path, rows: list[dict], cols: list[str]) -> None:
    """Write the detection rows to *path* as CSV, atomically (fsutil.atomic_write)."""
    buf = io.StringIO(newline="")
    w = csv.DictWriter(buf, fieldnames=cols)
    w.writeheader()
    w.writerows(rows)
    fsutil.atomic_write(path, buf.getvalue())


def deployment_for_raw(csv_path: Path, raw_root: Path):
    """The config.DEPLOYMENTS entry for a raw CSV's <site>/<location> folder, or a stub
    entry with no path or coordinates for an unregistered folder."""
    rel = csv_path.relative_to(raw_root)
    site, location = rel.parts[0], rel.parts[1]
    for d in config.DEPLOYMENTS:
        if d["site"] == site and d["location"] == location:
            return d
    return {"id": f"{site}/{location}", "site": site, "location": location,
            "lat": None, "lon": None}


def wav_name_from_csv(cp: Path) -> str:
    """The source WAV's name from a result CSV's name (<stem>.<classifier>.results.csv)."""
    stem = re.sub(r"\.results\.csv$", "", cp.name, flags=re.IGNORECASE)
    stem = re.sub(r"\.[A-Za-z0-9_]+$", "", stem)   # drop the classifier tag
    return stem + ".WAV"


def iter_detections(profile: str, min_conf: float | None = None):
    """Yield one detections-store row per result-CSV row for *profile*. Rows under
    *min_conf* and the site's excluded species are dropped. *min_conf* is a cut on top of
    the inference threshold the raw CSVs already carry."""
    raw_root = config.raw_dir(profile)
    # One result CSV per WAV, under <site>/<location>/. The glob skips the analyzer's
    # birdnet.analyze-params.csv.
    csvs = sorted(raw_root.rglob("*.results.csv"))
    print(f"found {len(csvs)} result files under {raw_root}")
    n_files_with_hits = 0
    offsets: dict[str, float] = {}
    adirs: dict[str, Path | None] = {}
    tzmodes: dict[str, str] = {}
    zones: dict[str, ZoneInfo] = {}
    coords: dict[str, tuple] = {}
    excls: dict[str, set[str]] = {}
    for cp in csvs:
        dep = deployment_for_raw(cp, raw_root)
        # A deployment's zone, coordinates, UTC offset and audio directory are resolved
        # once, on its first CSV, and kept by deployment id.
        if dep["id"] not in offsets:
            tz = config.get_source(dep)["filename_tz"]
            tzmodes[dep["id"]] = tz
            adir = config.deployment_audio_dir(dep) if "path" in dep else None
            loc = location.resolve_location(dep, adir)
            tzdep = ({**dep, "lat": loc.lat, "lon": loc.lon,
                      "tz": loc.tz or dep.get("tz")} if loc else dep)
            zones[dep["id"]] = config.deployment_tz(tzdep)
            if config.tz_is_fallback(tzdep):
                print(f"[{dep['id']}] no tz or coordinates; times in "
                      f"{zones[dep['id']].key} (BUSHCHORUS_LOCAL_TZ)")
            # Stored lat/lon are the resolved location, or empty. The registry's lat/lon are
            # a town placeholder (coords_placeholder) and stay out of the store.
            coords[dep["id"]] = ((loc.lat, loc.lon) if loc else ("", ""))
            if tz == "from-comment" and not (adir and adir.exists()):
                print(f"[{dep['id']}] audio directory not found ({adir}); filename times "
                      "read with offset 0")
            offsets[dep["id"]] = (am_meta.deployment_offset_hours(adir)
                                  if tz == "from-comment" and adir and adir.exists() else 0)
            adirs[dep["id"]] = adir if (adir and adir.exists()) else None
        dep_off = offsets[dep["id"]]
        adir = adirs[dep["id"]]
        tzmode = tzmodes[dep["id"]]
        zone = zones[dep["id"]]
        # The raw CSVs' lat and lon columns are the registry values at inference time and are
        # ignored.
        dep_lat, dep_lon = coords[dep["id"]]
        rows = list(csv.DictReader(cp.open(newline="", encoding="utf-8")))
        if min_conf is not None:
            rows = [r for r in rows if float(r["Confidence"]) >= min_conf]
        # Species the site excludes (config.site_exclusions) are dropped here. The raw CSVs
        # keep them, and a changed list takes effect on the next run.
        site_excl = excls.setdefault(dep["site"], config.site_exclusions(dep["site"]))
        if site_excl:
            rows = [r for r in rows if r["Scientific name"] not in site_excl]
        if rows:
            n_files_with_hits += 1
        for r in rows:
            wav = r.get("File") or wav_name_from_csv(cp)
            wavname = Path(wav).name
            # One deployment's WAVs can carry different UTC offsets. The offset is read from
            # each WAV's comment, or is the deployment offset when the WAV cannot be read.
            off = (am_meta.file_offset_hours(adir / wavname, default=dep_off)
                   if tzmode == "from-comment" and adir is not None else dep_off)
            start = float(r["Start (s)"])
            end = float(r["End (s)"])
            ft = am_meta.filename_start_time(wavname, off, tzmode, zone)
            det_dt = (ft + timedelta(seconds=start)) if ft else None
            yield {
                "site": dep["site"],
                "location": dep["location"],
                "deployment_id": dep["id"],
                "file": Path(wav).name,
                "detection_datetime": det_dt.isoformat() if det_dt else "",
                "date": det_dt.strftime("%Y-%m-%d") if det_dt else "",
                "hour": det_dt.hour if det_dt else None,
                "start_s": start,
                "end_s": end,
                "scientific_name": r["Scientific name"],
                "common_name": r["Common name"],
                "confidence": float(r["Confidence"]),
                "lat": dep_lat,
                "lon": dep_lon,
            }
    print(f"  ({n_files_with_hits} files had >=1 detection)")


def resolve_min_conf(profile: str, cli_value: float | None) -> float | None:
    """The store confidence floor: *cli_value* when given, else the profile's store_min_conf.
    None keeps every raw row."""
    if cli_value is not None:
        return cli_value
    return config.get_profile(profile).get("store_min_conf")


def main():
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--profile", default=config.DEFAULT_PROFILE,
                    choices=list(config.PROFILES),
                    help="which analysis outputs to aggregate (%(choices)s)")
    ap.add_argument("--min_conf", type=float, default=None,
                    help="drop detections below this confidence (extra cut on top of "
                         "the raw inference floor). Overrides the profile's default "
                         "store_min_conf (perch defaults to 0.999; birds/frogs keep all).")
    args = ap.parse_args()

    min_conf = resolve_min_conf(args.profile, args.min_conf)
    if min_conf is not None:
        src = "CLI" if args.min_conf is not None else f"{args.profile} profile default"
        print(f"applying store confidence floor: >= {min_conf} ({src})")
    rows = list(iter_detections(args.profile, min_conf=min_conf))
    if not rows:
        print(f"No {args.profile} detections found, so no store was written. Either the "
              f"analysis kept none, or step02_run_birdnet.py --profile {args.profile} "
              "has not run.")
        return

    cols = list(rows[0].keys())

    db_path = config.db_path(args.profile)
    detections_csv = config.detections_csv(args.profile)
    db_path.parent.mkdir(parents=True, exist_ok=True)

    write_detections_csv(detections_csv, rows, cols)

    detstore.build_detections_db(db_path, rows, cols)

    con = detstore.connect_ro(db_path)
    n_species = con.execute(
        "SELECT COUNT(DISTINCT common_name) FROM detections").fetchone()[0]
    print(f"\n[{args.profile}] {len(rows)} detections, {n_species} distinct species")
    print(f"wrote {db_path}")
    print(f"wrote {detections_csv}")
    print("\nTop 15 species:")
    for name, c in con.execute(
            "SELECT common_name, COUNT(*) c FROM detections "
            "GROUP BY common_name ORDER BY c DESC LIMIT 15"):
        print(f"  {c:>6}  {name}")
    con.close()


if __name__ == "__main__":
    main()
