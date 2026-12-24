#!/usr/bin/env python
"""Run the pipeline for each detector profile over the deployments.

Per profile: step02_run_birdnet.py, step03_aggregate.py and step05_report.py, then the
per-species resources the review app reads (for frogs step07_vicfrognet_reference_clips.py,
step06_reference_calls.py, step08_species_photos.py, step10_conservation_status.py) unless
--no-resources. step11_reconcile_reviews.py runs
once at the end. A failed step prints a warning and the run goes on. The exit status is
non-zero when a step before step11 failed.
Everything the run prints is also written to logs/run_all_<timestamp>.log.

Usage:
  python run_all.py                              # every profile, every deployment
  python run_all.py --profiles frogs             # one profile
  python run_all.py --deps <site>/<location>     # one deployment
  python run_all.py --profiles birdnet3 --files-of birds
                                                 # only the recordings birds has analysed
  python run_all.py --no-resources               # analyse, aggregate and report only
  python run_all.py --refresh                    # also re-check every conservation listing
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import config
import location

sys.path.insert(0, str(Path(__file__).resolve().parent))
import runlog
import staleness

PY = sys.executable
SCRIPTS = Path(__file__).resolve().parent
DEFAULT_REVIEW_URL = os.environ.get("BUSHCHORUS_REVIEW_URL", "http://localhost:8000")


def free_disk_preflight(url: str, exclude: set[str] | None = None) -> None:
    """Print the signed-off deployments, other than *exclude*, whose audio is still on
    local disk. It reports only, and returns with a note when webapp.storage or the
    review app is unavailable."""
    exclude = exclude or set()
    try:
        from webapp import storage
    except Exception as e:                       # webapp's dependencies missing: skip the preflight
        print(f"[storage] preflight unavailable ({e}); continuing.")
        return
    try:
        data = storage.fetch_signoffs(url)
    except Exception as e:
        print(f"[storage] review app unreachable at {url} ({e}); "
              "skipping the reclaimable-disk check — continuing.")
        return
    decisions = [d for d in data.get("deployments", [])
                 if d.get("deployment_id") not in exclude]
    report = storage.reclaimable(decisions)
    for b in report["blocked"]:
        print(f"[storage] ⚠ {b['deployment_id']}: {b['reason']}")
    if not report["items"]:
        print("[storage] no signed-off deployments are holding local disk "
              "(outside this run); nothing to remove.")
        return
    gb = report["total_mb"] / 1000
    print(f"[storage] {len(report['items'])} signed-off deployment(s) still local "
          f"— {gb:.1f} GB reclaimable:")
    for i in report["items"]:
        print(f"   {i['deployment_id']}  ({i['on_disk_mb']:,.0f} MB)")
    print(f"[storage] {storage.OFFLOAD_HINT}")


def run_command(cmd: list[str]) -> int:
    """Run *cmd* and pass its output to sys.stdout as it arrives, stderr included, so the
    run log holds it. Returns the exit status."""
    env = {**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONUTF8": "1"}
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          bufsize=0, env=env) as proc:
        assert proc.stdout is not None
        while chunk := proc.stdout.read(4096):
            sys.stdout.write(chunk.decode(errors="replace"))
            sys.stdout.flush()
    return proc.returncode


def run(script: str, *script_args) -> int:
    cmd = [PY, str(SCRIPTS / script), *map(str, script_args)]
    print(f"\n$ {' '.join(cmd)}", flush=True)
    rc = run_command(cmd)
    if rc != 0:
        print(f"  WARNING: {script} exited {rc}")
    return rc


def main():
    args = _parse_args()
    with runlog.console_log("run_all") as log_path:
        try:
            _run(args)
        finally:
            print(f"\nrun log: {log_path}")


def _parse_args() -> argparse.Namespace:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--profiles", nargs="+", default=list(config.PROFILES),
                    choices=list(config.PROFILES),
                    help="detectors to run (default: every profile)")
    ap.add_argument("--deps", nargs="+",
                    help="deployment id(s); default = all non-skipped")
    ap.add_argument("--threads", type=int, default=config.THREADS)
    ap.add_argument("--files-of", choices=list(config.PROFILES), default=None,
                    help="analyse only the recordings this profile has results for")
    ap.add_argument("--no-resources", action="store_true",
                    help="skip the per-species resource fetch (reference "
                         "calls 06/07, photos 08, conservation status 10) — for a "
                         "quick or offline re-run")
    ap.add_argument("--refresh", action="store_true",
                    help="re-fetch every species' conservation listing (else new only)")
    ap.add_argument("--review-url", default=DEFAULT_REVIEW_URL,
                    help="review app URL for the online-only preflight "
                         "(default %(default)s; set BUSHCHORUS_REVIEW_URL)")
    ap.add_argument("--skip-free-disk", action="store_true",
                    help="skip the start-of-run online-only preflight")
    return ap.parse_args()


def _run(args: argparse.Namespace) -> None:
    all_deps = [d["id"] for d in config.DEPLOYMENTS if not d["skip"]]
    base_deps = args.deps if args.deps else all_deps

    # Every deployment in this run needs a location before any step runs. A missing one is
    # asked for at a terminal, and otherwise the run aborts.
    scope = set(base_deps)
    scope_deps = [d for d in config.DEPLOYMENTS if d["id"] in scope]
    try:
        location.require_locations(
            scope_deps, config.deployment_audio_dir,
            interactive=sys.stdin.isatty())
    except location.MissingLocationError as e:
        print(f"\nABORT: {e}")
        sys.exit(2)

    # This run's deployments are left out of the report: the steps below read their audio.
    if not args.skip_free_disk:
        free_disk_preflight(args.review_url, exclude=set(base_deps))

    # Warn about any profile whose species report is older than its store, including the
    # profiles this run leaves out.
    if not staleness.print_warnings(staleness.check_profiles(list(config.PROFILES))):
        print("[staleness] every profile's species report is at least as new as "
              "its detections store.")

    rc_total = 0
    for profile in args.profiles:
        prof = config.get_profile(profile)
        if config.classifier_file_missing(prof):
            print(f"\nSKIP profile {profile!r}: classifier not found "
                  f"({prof['classifier']}). See models/vicfrognet/SOURCE.txt.")
            continue

        deps = list(base_deps)
        if profile == "frogs" and config.FROG_SKIP_DEPLOYMENTS:
            skip = set(config.FROG_SKIP_DEPLOYMENTS)
            dropped = [d for d in deps if d in skip]
            deps = [d for d in deps if d not in skip]
            if dropped:
                print(f"[frogs] skipping dry sites: {dropped}")
        if not deps:
            print(f"[{profile}] no deployments to run.")
            continue

        print(f"\n########## profile: {profile}  ({len(deps)} deployment(s)) ##########")
        files_of = ["--files-of", args.files_of] if args.files_of else []
        analysed = run("step02_run_birdnet.py", "--profile", profile,
                       "--dep", *deps, "--threads", args.threads, *files_of)
        rc_total |= analysed
        store = config.db_path(profile)
        # Two seconds earlier, the coarsest modification time a filesystem keeps.
        aggregated_at = time.time() - 2
        rc_total |= run("step03_aggregate.py", "--profile", profile)
        # step03_aggregate writes no store when it is given no detection.
        if not store.exists():
            if analysed != 0:
                print(f"\nWARNING: the {profile} analysis failed, so no results were "
                      "written for it. Its error is above and in the run log.")
            else:
                print(f"\nWARNING: {profile} found no detections in these recordings. "
                      "No results, report or species resources were written for it.")
            continue
        if store.stat().st_mtime < aggregated_at:
            written = time.strftime("%Y-%m-%d %H:%M", time.localtime(store.stat().st_mtime))
            cause = (f"the {profile} analysis failed" if analysed != 0
                     else f"{profile} found no detections in these recordings")
            print(f"\nWARNING: {cause}. The results are from an earlier run ({written}), "
                  "and the report and species resources below are built from them.")
        rc_total |= run("step05_report.py", "--profile", profile)

        if not args.no_resources:
            # step07 runs before step06, which skips a species that already has a reference.
            if profile == "frogs":
                # Reference clips from the VicFrogNET training data first.
                # step06_reference_calls.py below fetches the species it lacks.
                train = config.MODELS / "vicfrognet" / "training_data"
                if train.exists():
                    rc_total |= run("step07_vicfrognet_reference_clips.py")
                else:
                    print("[frogs] VicFrogNET training_data not found; "
                          "skipping 07 — 06 will fetch references instead.")
            rc_total |= run("step06_reference_calls.py", "--profile", profile)
            rc_total |= run("step08_species_photos.py", "--profile", profile)
            status_args = ["--profile", profile]
            if args.refresh:
                status_args.append("--refresh")
            rc_total |= run("step10_conservation_status.py", *status_args)

    # The rebuilt stores can orphan review verdicts, which step11 reports. It runs once, and
    # its exit code is left out of the run's exit status.
    print("\n########## review reconciliation ##########")
    run("step11_reconcile_reviews.py")

    print("\nAll done.")
    sys.exit(rc_total)


if __name__ == "__main__":
    main()
