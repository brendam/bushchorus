"""The per-pair precision table: one row per detector and species in a class with the
estimate, the co and alone rates and the re-listen agreement
(docs/precision-estimation.md §What to report).

    python -m webapp.precision_report [--scope all|batch|<deployment>]

writes reports/precision-<class>.csv for every class with detections, the rates the
signed-in reviewer's, and reports/relisten-agreement.csv, every reviewer's re-listen
agreement by month.
"""
from __future__ import annotations

import argparse
import csv
import io
import sys
from pathlib import Path

from . import db, order, relisten, settings

COLUMNS = (
    "class", "detector", "scientific_name", "common_name", "detections", "verified", "run",
    "stage", "total", "more_needed", "finished", "precision", "ci_low", "ci_high", "floor",
    "ceiling", "correct_hits", "correct_low", "correct_high", "pct_uncertain",
    "co_verified", "co_rate", "alone_verified", "alone_rate",
    "relisten_own_agree", "relisten_own_total", "relisten_row_agree", "relisten_row_total",
)
AGREEMENT_COLUMNS = ("reviewer_id", "month", "kind", "agree", "total")


def _rate(good: int, n: int) -> float | None:
    return round(good / n, 4) if n else None


def rows(cls: str, scope_ids: list[str] | None = None) -> list[dict]:
    """One row per pool of the class in scope, most detections first."""
    state = order.ClassState(cls, scope_ids)
    names = {r["scientific_name"]: r for r in db.species_rows_for_class(cls, scope_ids)}
    out = []
    for pool in state.pools():
        est = pool.estimate
        strata = pool.strata_rates()
        agree = relisten.agreement([pool.detector], pool.sci)
        sp = names.get(pool.sci, {})
        counts = pool.counts()
        out.append({
            "class": cls, "detector": pool.detector, "scientific_name": pool.sci,
            "common_name": sp.get("display_name") or sp.get("common_name") or "",
            "detections": pool.size, "verified": pool.plan.verified, "run": pool.plan.run,
            "stage": pool.plan.stage, "total": pool.plan.total,
            "more_needed": pool.plan.more_needed, "finished": pool.plan.finished,
            "precision": round(est.point, 4) if est else None,
            "ci_low": round(est.ci_low, 4) if est else None,
            "ci_high": round(est.ci_high, 4) if est else None,
            "floor": round(est.lower, 4) if est else None,
            "ceiling": round(est.upper, 4) if est else None,
            "correct_hits": round(pool.size * est.point, 1) if est else None,
            "correct_low": round(pool.size * est.ci_low, 1) if est else None,
            "correct_high": round(pool.size * est.ci_high, 1) if est else None,
            "pct_uncertain": (round(counts["uncertain"] / pool.plan.verified, 4)
                              if pool.plan.verified else None),
            "co_verified": strata["co"][1], "co_rate": _rate(*strata["co"]),
            "alone_verified": strata["alone"][1], "alone_rate": _rate(*strata["alone"]),
            "relisten_own_agree": agree["own"]["agree"],
            "relisten_own_total": agree["own"]["total"],
            "relisten_row_agree": agree["row"]["agree"],
            "relisten_row_total": agree["row"]["total"],
        })
    out.sort(key=lambda r: (-r["detections"], r["scientific_name"], r["detector"]))
    return out


def to_csv(table: list[dict]) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=COLUMNS, lineterminator="\n")
    w.writeheader()
    for r in table:
        w.writerow({k: ("" if r[k] is None else r[k]) for k in COLUMNS})
    return buf.getvalue()


def write(cls: str, scope_ids: list[str] | None, out_dir: Path) -> Path:
    path = out_dir / f"precision-{cls}.csv"
    path.write_text(to_csv(rows(cls, scope_ids)), encoding="utf-8")
    return path


def write_agreement(profiles: list[str], out_dir: Path) -> Path:
    """relisten-agreement.csv, every reviewer's re-listen agreement. --scope does not apply."""
    path = out_dir / "relisten-agreement.csv"
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=AGREEMENT_COLUMNS, lineterminator="\n")
    w.writeheader()
    w.writerows(relisten.agreement_by_month(profiles))
    path.write_text(buf.getvalue(), encoding="utf-8")
    return path


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Write the per-pair precision table of every class with detections.")
    ap.add_argument("--scope", default=settings.SCOPE_ALL,
                    help="all, batch or one deployment id (default all)")
    ap.add_argument("--out", type=Path, default=settings.config.REPORTS,
                    help="folder for the CSVs (default reports/)")
    args = ap.parse_args(argv)
    scope_ids = settings.scope_deployment_ids(args.scope)
    args.out.mkdir(parents=True, exist_ok=True)
    classes = db.classes_with_data()
    for cls in classes:
        print(write(cls, scope_ids, args.out))
    detectors = sorted({p for cls in classes for p in settings.class_detectors(cls)})
    print(write_agreement(detectors, args.out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
