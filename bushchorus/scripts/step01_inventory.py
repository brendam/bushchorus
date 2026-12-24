#!/usr/bin/env python
"""Inventory of the recordings in every deployment in config.DEPLOYMENTS.

Writes reports/inventory.csv, one row per WAV with its start time, sample rate, gain and
location, and prints a summary per deployment. A skipped deployment is still listed, with
its `skip` column set.
"""
from __future__ import annotations

import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import config
import location

sys.path.insert(0, str(Path(__file__).resolve().parent))
import am_meta

# The inventory.csv header. DictWriter raises on a row key in main() that is not listed here.
INVENTORY_COLUMNS = ["site", "location", "deployment_id", "source", "file", "abs_path",
                     "start_datetime", "parsed_ok", "size_bytes", "sample_rate", "gain",
                     "lat", "lon", "location_source", "skip", "filename_utc_offset"]


def parse_start_time(name: str, offset_hours: float, filename_tz: str, local_tz):
    """The start time from a WAV filename in *local_tz*, and whether the filename parsed."""
    dt = am_meta.filename_start_time(name, offset_hours, filename_tz, local_tz)
    return dt, dt is not None


def read_config_txt(folder: Path) -> dict:
    cfg = {}
    p = folder / "CONFIG.TXT"
    if not p.exists():
        return cfg
    for line in p.read_text(errors="ignore", encoding="utf-8").splitlines():
        if ":" in line:
            k, _, v = line.partition(":")
            cfg[k.strip()] = v.strip()
    return cfg


def sample_rate_from_wavs(wavs) -> str:
    """Sample rate from the first WAV header that opens, or "" when none does. For a
    deployment whose CONFIG.TXT has no rate. A deployment's WAVs share one rate."""
    import wave
    for p in wavs[:20]:
        try:
            with wave.open(str(p)) as w:
                return str(w.getframerate())
        except Exception:
            continue
    return ""


def main():
    rows = []
    print(f"{'deployment':32} {'files':>7} {'first':>12} {'last':>12}  notes")
    print("-" * 90)
    for dep in config.DEPLOYMENTS:
        folder = config.deployment_audio_dir(dep)
        if not folder.exists():
            print(f"{dep['id']:32} {'MISSING':>7}  (path not found: {folder})")
            continue
        cfg = read_config_txt(folder)
        sr = cfg.get("Sample rate (Hz)", "")
        gain = cfg.get("Gain", "")
        src = dep.get("source", config.DEFAULT_SOURCE)
        filename_tz = config.get_source(dep)["filename_tz"]
        # AudioMoth filenames are in the offset each WAV's comment records, read per file below
        # with this deployment value as the fallback. Other sources are in local time.
        dep_off = am_meta.deployment_offset_hours(folder) if filename_tz == "from-comment" else 0
        # The reported coordinates and the timezone come from the resolved location.
        loc = location.resolve_location(dep, folder)
        tzdep = ({**dep, "lat": loc.lat, "lon": loc.lon, "tz": loc.tz or dep.get("tz")}
                 if loc else dep)
        local_tz = config.deployment_tz(tzdep)
        if config.tz_is_fallback(tzdep):
            print(f"{dep['id']:32} no tz or coordinates; times in {local_tz.key} "
                  "(BUSHCHORUS_LOCAL_TZ)")
        wavs = sorted(p for p in folder.iterdir()
                      if p.is_file() and p.suffix.lower() == ".wav")
        if not str(sr).strip().isdigit():        # no rate in CONFIG.TXT: read a WAV header
            sr = sample_rate_from_wavs(wavs)
        times = []
        for p in wavs:
            off = (am_meta.file_offset_hours(p, default=dep_off)
                   if filename_tz == "from-comment" else 0)
            dt, ok = parse_start_time(p.name, off, filename_tz, local_tz)
            if ok:
                times.append(dt)
            rows.append({
                "site": dep["site"],
                "location": dep["location"],
                "deployment_id": dep["id"],
                "source": src,
                "file": p.name,
                "abs_path": str(p),
                "start_datetime": dt.isoformat() if dt else "",
                "parsed_ok": ok,
                "size_bytes": p.stat().st_size,
                "sample_rate": sr,
                "gain": gain,
                "lat": loc.lat if loc else "",
                "lon": loc.lon if loc else "",
                "location_source": loc.source if loc else "MISSING",
                "skip": dep["skip"],
                "filename_utc_offset": off if filename_tz == "from-comment" else "",
            })
        first = min(times).strftime("%Y-%m-%d") if times else "-"
        last = max(times).strftime("%Y-%m-%d") if times else "-"
        flags = [f"fn=UTC{dep_off:+g}" if filename_tz == "from-comment" else "fn=local"]
        if src != config.DEFAULT_SOURCE:
            flags.append(src)
        if dep["skip"]:
            flags.append("SKIP/duplicate")
        flags.append(f"pos={loc.source}" if loc else "NO-POSITION")
        note = "; ".join(flags)
        print(f"{dep['id']:32} {len(wavs):>7} {first:>12} {last:>12}  {note}")

    config.REPORTS.mkdir(parents=True, exist_ok=True)
    out = config.REPORTS / "inventory.csv"
    with out.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=INVENTORY_COLUMNS)
        w.writeheader()
        w.writerows(rows)

    total = len(rows)
    unparsed = sum(1 for r in rows if not r["parsed_ok"])
    active = sum(1 for r in rows if not r["skip"])
    print("-" * 90)
    print(f"total files: {total}   active (non-skipped): {active}   "
          f"unparsed timestamps: {unparsed}")
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
