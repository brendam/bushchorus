#!/usr/bin/env python
"""Summary tables and activity charts from a profile's detections.

Reads results/<profile>/detections.sqlite and writes CSV tables and PNG charts to
reports/<profile>/. A detection count is a count of segment hits, one row per species per
analysis window, so a species that calls continuously is counted many times. The activity
and occupancy tables count vocal events and presence per time bin (docs/counting-units.md).
"""
from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import config

sys.path.insert(0, str(Path(__file__).resolve().parent))
import metrics
import staleness
import taxonomy


def daily_counts(df: pd.DataFrame) -> pd.Series:
    """Detections on each date from the first to the last, NaN on a date with none. A line
    chart breaks at a NaN."""
    counts = df.assign(date=pd.to_datetime(df["date"])).groupby("date").size()
    return counts.reindex(pd.date_range(counts.index.min(), counts.index.max()))


def window_seconds(df: pd.DataFrame) -> float:
    """The detector's analysis-window length: the commonest detection length in *df*."""
    return float((df["end_s"] - df["start_s"]).round(2).mode().iloc[0])


def with_display_names(df: pd.DataFrame) -> pd.DataFrame:
    """*df* with `common_name` replaced by each species' display name."""
    overrides = taxonomy.read_common_lookup(config.species_common_overrides_path())
    lookup = taxonomy.read_common_lookup(config.species_common_path())
    stored = df.groupby("scientific_name")["common_name"].first()
    names = {sci: taxonomy.display_name(str(sci), common, overrides, lookup)
             for sci, common in stored.items()}
    return df.assign(common_name=df["scientific_name"].map(names))


def deployment_comparison(df: pd.DataFrame, eff: pd.DataFrame) -> pd.DataFrame:
    """Segment hits per recorded hour and species count for each deployment.

    When no deployment has recorded hours, the rate becomes raw segment hits and only
    deployments with detections are listed."""
    species = df.groupby("deployment_id")["scientific_name"].nunique()
    if eff["recorded_hours"].notna().any():
        out = pd.DataFrame({
            "segment_hits_per_rec_hour": eff["segment_hits_per_rec_hour"],
            "species": species.reindex(eff.index).fillna(0).astype(int)})
        out.index = pd.Index([f"{d} ({h:.1f} h)" for d, h
                              in zip(eff.index, eff["recorded_hours"], strict=True)])
    else:
        out = pd.DataFrame({"segment_hits": df.groupby("deployment_id").size(),
                            "species": species})
    return out.sort_values(out.columns[0])


def main():
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--profile", default=config.DEFAULT_PROFILE,
                    choices=list(config.PROFILES),
                    help="which detections to report on (%(choices)s)")
    args = ap.parse_args()

    db_path = config.db_path(args.profile)
    reports = config.reports_dir(args.profile)
    if not db_path.exists():
        sys.exit(f"No {db_path} — run step03_aggregate.py --profile {args.profile} first.")
    con = sqlite3.connect(db_path)
    df = pd.read_sql("SELECT * FROM detections", con)
    con.close()
    if df.empty:
        sys.exit("detections table is empty.")
    df = with_display_names(df)
    reports.mkdir(parents=True, exist_ok=True)

    # ---- summary tables -----------------------------------------------------
    sp = (df.groupby("scientific_name")
            .agg(common_name=("common_name", "first"),
                 detections=("scientific_name", "size"),
                 mean_conf=("confidence", "mean"),
                 max_conf=("confidence", "max"),
                 deployments=("deployment_id", "nunique"))
            .sort_values("detections", ascending=False).round(3))
    sp.to_csv(reports / "species_summary.csv")

    (df.pivot_table(index=["scientific_name", "common_name"], columns="deployment_id",
                    values="confidence", aggfunc="size", fill_value=0)
       .to_csv(reports / "species_by_deployment.csv"))
    (df.pivot_table(index=["scientific_name", "common_name"], columns="hour",
                    values="confidence", aggfunc="size", fill_value=0)
       .to_csv(reports / "species_by_hour.csv"))
    (df.groupby(["date", "deployment_id"]).size().rename("detections")
       .reset_index().to_csv(reports / "detections_by_date.csv", index=False))

    # ---- counting units ---------------------------------------------------------
    activity = metrics.species_activity(df, gap_s=config.EVENT_GAP_S)
    activity.to_csv(reports / "species_activity.csv")
    occupancy = metrics.species_occupancy(df)
    occupancy.to_csv(reports / "species_occupancy.csv")
    metrics.species_occupancy_by_deployment(df).to_csv(
        reports / "species_occupancy_by_deployment.csv")

    # Per deployment: segment hits, vocal events and hours with a detection, with rates
    # per recorded hour (metrics.recording_effort_hours).
    effort = metrics.recording_effort_hours()
    det_by_dep = df.groupby("deployment_id").size().rename("segment_hits")
    ev_by_dep = (metrics.add_event_ids(df, config.EVENT_GAP_S)
                 .query("event_id >= 0").groupby("deployment_id")["event_id"]
                 .nunique().rename("events"))
    hours_by_dep = (df.assign(_d=metrics.local_wallclock(df["detection_datetime"]))
                    .dropna(subset=["_d"])
                    .assign(hb=lambda x: x["_d"].dt.strftime("%Y-%m-%d %H"))
                    .groupby("deployment_id")["hb"].nunique().rename("hours_present"))
    eff = pd.concat([effort.rename("recorded_hours"),
                     det_by_dep, ev_by_dep, hours_by_dep], axis=1)
    # Keeps only the deployments with recorded hours: the sources config.SOURCE_TYPES marks
    # effort_comparable.
    if not effort.empty:
        eff = eff[eff.index.isin(effort.index)]
    counts = ["segment_hits", "events", "hours_present"]
    eff[counts] = eff[counts].fillna(0).astype(int)
    eff["segment_hits_per_rec_hour"] = (eff["segment_hits"] / eff["recorded_hours"]).round(2)
    eff["events_per_rec_hour"] = (eff["events"] / eff["recorded_hours"]).round(2)
    eff.round(2).to_csv(reports / "effort_by_deployment.csv")

    # ---- charts -------------------------------------------------------------
    top = sp.head(20)[::-1]
    plt.figure(figsize=(9, 8))
    plt.barh(top["common_name"], top["detections"], color="#3a7d44")
    plt.title("Top 20 species by detections")
    plt.xlabel("detections")
    plt.tight_layout()
    plt.savefig(reports / "top_species.png", dpi=130)
    plt.close()

    by_hour = df.groupby("hour").size().reindex(range(24), fill_value=0)
    plt.figure(figsize=(9, 4.5))
    plt.bar(by_hour.index, by_hour.to_numpy(), color="#2b6cb0")
    plt.title("Detection activity by hour of day (local time)")
    plt.xlabel("hour")
    plt.ylabel("detections")
    plt.xticks(range(0, 24))
    plt.tight_layout()
    plt.savefig(reports / "activity_by_hour.png", dpi=130)
    plt.close()

    by_date = daily_counts(df)
    plt.figure(figsize=(11, 4.5))
    plt.plot(by_date.index, by_date.to_numpy(), color="#9b2226", marker=".", markersize=3)
    plt.title("Detections over time")
    plt.xlabel("date")
    plt.ylabel("detections")
    plt.tight_layout()
    plt.savefig(reports / "detections_over_time.png", dpi=130)
    plt.close()

    comp = deployment_comparison(df, eff)
    measure = comp.columns[0]
    xlabel = ("segment hits per recorded hour" if measure == "segment_hits_per_rec_hour"
              else "segment hits")
    fig, ax1 = plt.subplots(figsize=(9, 5))
    ax1.barh(comp.index, comp[measure], color="#3a7d44")
    ax1.set_xlabel(xlabel, color="#3a7d44")
    ax2 = ax1.twiny()
    ax2.plot(comp["species"], comp.index, "o", color="#bb3e03")
    ax2.set_xlim(left=0)
    ax2.set_xlabel("distinct species", color="#bb3e03")
    plt.title(f"Deployment comparison\n{xlabel} (bars), distinct species (dots)")
    plt.tight_layout()
    plt.savefig(reports / "deployment_comparison.png", dpi=130)
    plt.close()

    topact = activity.sort_values("segment_hits", ascending=False).head(15)[::-1]
    ypos = range(len(topact))
    plt.figure(figsize=(9, 7))
    plt.barh([y + 0.2 for y in ypos], topact["segment_hits"], height=0.4,
             color="#bdbdbd", label=f"segment hits ({window_seconds(df):g} s windows)")
    plt.barh([y - 0.2 for y in ypos], topact["events"], height=0.4,
             color="#3a7d44", label=f"vocal events (gap ≤ {config.EVENT_GAP_S:g}s)")
    plt.yticks(list(ypos), list(topact["common_name"]))
    plt.title("Segment hits vs vocal events (calling bouts)")
    plt.xlabel("count")
    plt.legend()
    plt.tight_layout()
    plt.savefig(reports / "hits_vs_events.png", dpi=130)
    plt.close()

    total_events = int(activity["events"].sum())
    print(f"{len(df)} segment hits, {total_events} vocal events, "
          f"{df['scientific_name'].nunique()} species")
    print(f"wrote 8 CSVs + 5 PNGs to {reports}")

    # Warn about any other profile whose species_summary.csv is older than its store.
    others = [p for p in config.PROFILES if p != args.profile]
    staleness.print_warnings(staleness.check_profiles(others))


if __name__ == "__main__":
    main()
