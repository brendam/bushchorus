"""Whether a derived report is older than the detection store it was built from.

Compares the modification time of each profile's store with its species_summary.csv, and
formats the warning lines that name the step05_report.py command to rebuild. It only
warns: it never rebuilds or deletes a report, and its findings never fail a run. Used by
step05_report.py, run_all.py and step11_reconcile_reviews.py.
"""
from __future__ import annotations

from pathlib import Path
from typing import Callable

# The report checked by default: the first CSV step05_report.py writes, in each profile's
# reports_dir.
SPECIES_REPORT = "species_summary.csv"

SECONDS_PER_DAY = 86400.0


def check_report(store: Path, report: Path) -> dict:
    """The state of *report* against *store* by mtime: `current`, `stale`, `missing` (a
    store with no report) or `no-store`, which is never stale."""
    store, report = Path(store), Path(report)
    if not store.exists():
        return {"state": "no-store", "stale": False, "behind_days": 0.0,
                "store": str(store), "report": str(report)}
    if not report.exists():
        return {"state": "missing", "stale": True, "behind_days": 0.0,
                "store": str(store), "report": str(report)}

    store_mtime = store.stat().st_mtime
    report_mtime = report.stat().st_mtime
    # Equal mtimes count as current: a report can be written in the same second as its store.
    if report_mtime >= store_mtime:
        return {"state": "current", "stale": False, "behind_days": 0.0,
                "store": str(store), "report": str(report),
                "store_mtime": store_mtime, "report_mtime": report_mtime}
    return {"state": "stale", "stale": True,
            "behind_days": (store_mtime - report_mtime) / SECONDS_PER_DAY,
            "store": str(store), "report": str(report),
            "store_mtime": store_mtime, "report_mtime": report_mtime}


def check_profiles(profiles, db_path: Callable[[str], Path] | None = None,
                   reports_dir: Callable[[str], Path] | None = None,
                   report_name: str = SPECIES_REPORT) -> dict[str, dict]:
    """check_report() for each profile, with the store and report paths from config unless
    given."""
    if db_path is None or reports_dir is None:
        import config
        db_path = db_path or config.db_path
        reports_dir = reports_dir or config.reports_dir
    return {p: check_report(db_path(p), reports_dir(p) / report_name)
            for p in profiles}


def any_stale(checks: dict[str, dict]) -> bool:
    return any(c["stale"] for c in checks.values())


def warning_lines(checks: dict[str, dict], report_name: str = SPECIES_REPORT) -> list[str]:
    """One warning line per stale profile, naming the step05_report.py command that rebuilds
    its report. [] when everything is current."""
    lines: list[str] = []
    for profile, c in sorted(checks.items()):
        if not c["stale"]:
            continue
        if c["state"] == "missing":
            lines.append(
                f"[staleness] ⚠ {profile}: no {report_name} at all, but "
                f"{c['store']} exists — nothing has ever been reported for this "
                f"profile. Run: python scripts/step05_report.py --profile {profile}")
        else:
            lines.append(
                f"[staleness] ⚠ {profile}: {report_name} is "
                f"{c['behind_days']:.1f} days older than detections.sqlite — the "
                f"figures in it predate the current store (exclusions and "
                f"threshold changes since are NOT reflected). Run: "
                f"python scripts/step05_report.py --profile {profile}")
    return lines


def print_warnings(checks: dict[str, dict], report_name: str = SPECIES_REPORT) -> bool:
    """Print the warnings; return True if any were printed."""
    lines = warning_lines(checks, report_name)
    for line in lines:
        print(line)
    return bool(lines)
