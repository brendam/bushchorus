#!/usr/bin/env python
"""Run a detector profile over deployment folders.

A BirdNET profile runs birdnet_analyzer.analyze over each folder's WAVs in batches, writing
one results CSV per WAV into config.raw_out_dir(). The perch profile runs perch_infer
in-process. A re-run skips files that already have results.

Usage:
  python step02_run_birdnet.py --all                        # every deployment
  python step02_run_birdnet.py --all --profile frogs        # one profile
  python step02_run_birdnet.py --dep <site>/<location>      # one deployment
  python step02_run_birdnet.py --pilot                      # config.PILOT_ID only
  python step02_run_birdnet.py --all --min_conf 0.6         # override the profile's floor
  python step02_run_birdnet.py --all --profile birdnet3 --files-of birds
                                                            # only the WAVs birds has analysed
"""
from __future__ import annotations

import argparse
import logging
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import config
import location

sys.path.insert(0, str(Path(__file__).resolve().parent))
import am_meta
import runlog

PY = sys.executable  # BirdNET-Analyzer runs under this interpreter
BATCH_SIZE = 500
COPY_LIMIT = 2 * 10**9  # bytes
log = logging.getLogger(__name__)


def birdnet_week(dt: datetime) -> int:
    """BirdNET week in [1,48] (4 weeks per month)."""
    return (dt.month - 1) * 4 + min((dt.day - 1) // 7 + 1, 4)


def deployment_midpoint_week(dep: dict) -> int | None:
    """BirdNET week of the midpoint of the folder's filename dates, or None when none parse."""
    folder = config.deployment_audio_dir(dep)
    dates = []
    for p in folder.iterdir():
        if p.suffix.lower() == ".wav":
            # Only the date is used, so the filename is parsed without its offset.
            dt = am_meta.parse_filename_naive(p.name)
            if dt is not None:
                dates.append(datetime(dt.year, dt.month, dt.day))
    if not dates:
        return None
    if len(dates) == 1:
        mid = dates[0]
    else:
        mid = min(dates) + (max(dates) - min(dates)) / 2
    week = birdnet_week(mid)
    return week if 1 <= week <= 48 else None


def analysed_stems(out: Path) -> set[str]:
    """The WAV stems that have a results CSV in *out*, whichever detector wrote it."""
    if not out.exists():
        return set()
    return {re.sub(r"\.[A-Za-z0-9_]+$", "", p.name[:-len(".results.csv")])
            for p in out.glob("*.results.csv")}


def files_to_analyse(dep: dict, profile: str, files_of: str | None = None) -> list[str]:
    """The deployment's WAV names without *profile* results. *files_of* keeps only the names
    that profile has results for."""
    folder = config.deployment_audio_dir(dep)
    done = analysed_stems(config.raw_out_dir(dep, profile))
    todo = sorted(p.name for p in folder.iterdir()
                  if p.suffix.lower() == ".wav" and not p.name.startswith(".")
                  and p.stem not in done)
    if files_of is not None:
        theirs = analysed_stems(config.raw_out_dir(dep, files_of))
        todo = [n for n in todo if Path(n).stem in theirs]
    return todo


def analyze_command(indir: Path, out: Path, prof: dict, min_conf: float, threads: int,
                    geo: list[str]) -> list[str]:
    """The analyser command for one batch folder. *geo* holds the range-filter arguments."""
    cmd = [
        PY, "-m", "birdnet_analyzer.analyze", str(indir),
        "-o", str(out),
        "--min_conf", str(min_conf),
        "--n_workers", str(threads),
        "--rtype", "csv",
        "--split_tables",
    ]
    if prof["classifier"] is not None:
        # A custom classifier replaces BirdNET's model. Its labels load from the *_Labels.txt
        # beside the .tflite.
        cmd += ["--classifier", str(prof["classifier"])]
    else:
        cmd += ["--birdnet", str(prof["model"])]
    return cmd + geo


def link_or_copy(src: Path, dst: Path) -> int:
    """Returns the bytes copied, 0 for a link."""
    for link in (dst.symlink_to, dst.hardlink_to):
        try:
            link(src)
            return 0
        except OSError:
            continue
    shutil.copyfile(src, dst)
    return dst.stat().st_size


def run_deployment(dep: dict, profile: str, min_conf: float, threads: int,
                   files_of: str | None = None) -> int:
    prof = config.get_profile(profile)
    if prof["classifier"] == "perch":
        # Perch runs in-process through perch_infer.
        import perch_infer  # imported only for a perch run
        return perch_infer.run_deployment(dep, min_conf, prof.get("allowlist"))
    folder = config.deployment_audio_dir(dep)
    out = config.raw_out_dir(dep, profile)
    out.mkdir(parents=True, exist_ok=True)
    log.info("=== [%s] %s ===", profile, dep["id"])
    log.info("audio : %s", folder)
    log.info("out   : %s", out)
    todo = files_to_analyse(dep, profile, files_of)
    log.info("files : %d to analyse%s", len(todo),
             f" (only those {files_of} has analysed)" if files_of else "")
    if not todo:
        return 0
    if prof["classifier"] is not None:
        log.info("model : %s", Path(prof["classifier"]).name)
    else:
        log.info("model : BirdNET %s", prof["model"])
    geo: list[str] = []
    if prof["use_geo"]:
        week = deployment_midpoint_week(dep) if prof["use_week"] else None
        loc = location.resolve_location(dep, folder)
        if loc is not None:
            geo += ["--lat", str(loc.lat), "--lon", str(loc.lon)]
            if week is not None:                   # without --week the filter covers the whole year
                geo += ["--week", str(week)]
            geo += ["--additional_columns", "lat", "lon", "week"]
            log.info("coords: %s, %s (%s)  week=%s", loc.lat, loc.lon, loc.source,
                     week if week is not None else "off")
        else:
            # No location: the run goes ahead without the range filter. run_all.py's preflight
            # stops a run before this in normal use.
            log.warning("coords: NONE — BirdNET geographic range filter disabled "
                        "(set a location; see docs/audiomoth-position-setting.md)")
    log.info("min_conf=%s  threads=%s", min_conf, threads)
    done = 0
    while done < len(todo):
        with tempfile.TemporaryDirectory(prefix="bushchorus-batch-") as td:
            copied = 0
            for name in todo[done:done + BATCH_SIZE]:
                copied += link_or_copy(folder / name, Path(td) / name)
                done += 1
                if copied >= COPY_LIMIT:
                    break
            rc = subprocess.call(analyze_command(Path(td), out, prof, min_conf, threads, geo))
        if rc != 0:
            return rc
    return 0


def main():
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--pilot", action="store_true", help="run config.PILOT_ID only")
    g.add_argument("--all", action="store_true", help="run all non-skipped deployments")
    g.add_argument("--dep", nargs="+", help="specific deployment id(s)")
    ap.add_argument("--profile", default=config.DEFAULT_PROFILE,
                    choices=list(config.PROFILES),
                    help="birds = BirdNET 2.4, birdnet3 = BirdNET 3.0, frogs = VicFrogNET, "
                         "perch = Perch 2.0")
    ap.add_argument("--min_conf", type=float, default=None,
                    help="override the profile's confidence threshold")
    ap.add_argument("--threads", type=int, default=config.THREADS)
    ap.add_argument("--files-of", choices=list(config.PROFILES), default=None,
                    help="analyse only the recordings this profile has results for")
    args = ap.parse_args()

    prof = config.get_profile(args.profile)
    if args.files_of is not None and prof["classifier"] == "perch":
        sys.exit(f"--files-of does not apply to the {args.profile!r} profile: "
                 "perch runs over every recording of a deployment.")
    min_conf = args.min_conf if args.min_conf is not None else prof["min_conf"]
    if config.classifier_file_missing(prof):
        sys.exit(f"profile {args.profile!r} classifier not found: {prof['classifier']}\n"
                 f"Download it first (see SOURCE.txt in {Path(prof['classifier']).parent}).")

    if args.pilot:
        if config.PILOT_ID is None:
            sys.exit("--pilot: no deployment is registered")
        deps = [config.get_deployment(config.PILOT_ID)]
    elif args.dep:
        deps = [config.get_deployment(d) for d in args.dep]
    else:
        deps = [d for d in config.DEPLOYMENTS if not d["skip"]]

    skipped = [d["id"] for d in deps if d["skip"]]
    deps = [d for d in deps if not d["skip"]]

    log_path = runlog.setup_logging(args.profile, [d["id"] for d in deps])
    if skipped:
        log.info("skipping duplicate/excluded deployments: %s", skipped)
    log.info("logging to %s", log_path)
    log.info("[%s] processing %d deployment(s): %s",
             args.profile, len(deps), [d["id"] for d in deps])

    rc_total = 0
    batch_t0 = time.perf_counter()
    batch_files = 0
    for dep in deps:
        out = config.raw_out_dir(dep, args.profile)
        before = runlog.count_results(out)
        start_dt = datetime.now()
        t0 = time.perf_counter()

        rc = run_deployment(dep, args.profile, min_conf, args.threads, args.files_of)

        elapsed = time.perf_counter() - t0
        end_dt = datetime.now()
        analysed = max(0, runlog.count_results(out) - before)
        batch_files += analysed
        rate = analysed * 3600 / elapsed if elapsed > 0 else 0
        log.info("[perf] %s: %d files in %s = %.0f files/hr",
                 dep["id"], analysed, runlog.fmt_hms(elapsed), rate)
        runlog.log_perf({
            "start": start_dt.isoformat(timespec="seconds"),
            "end": end_dt.isoformat(timespec="seconds"),
            "elapsed_s": round(elapsed, 1),
            "profile": args.profile,
            "deployment": dep["id"],
            "files_analysed": analysed,
            "files_per_hr": round(rate, 1),
            "rc": rc,
        })
        if rc != 0:
            log.warning("analyzer exited %s for %s", rc, dep["id"])
            rc_total |= rc

    batch_elapsed = time.perf_counter() - batch_t0
    batch_rate = batch_files * 3600 / batch_elapsed if batch_elapsed > 0 else 0
    log.info("[perf] TOTAL: %d files across %d deployment(s) in %s = %.0f files/hr",
             batch_files, len(deps), runlog.fmt_hms(batch_elapsed), batch_rate)
    log.info("[perf] per-deployment perf appended to %s", runlog.PERF_LOG)
    log.info("Done. Next: python scripts/step03_aggregate.py --profile %s", args.profile)
    sys.exit(rc_total)


if __name__ == "__main__":
    main()
