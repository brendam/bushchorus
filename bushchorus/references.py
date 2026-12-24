"""Helpers for species reference clips.

A species' reference clips live in `<clips root>/<profile>/<safe(scientific_name)>/`,
named `_REFERENCE_*`. This module holds that folder's `_REFERENCE_source.txt` and
`_REFERENCE_credits.csv` sidecars, the reference_sources.csv manifest, the Xeno-canto
`type` categories and the no-derivatives licence test.
"""
from __future__ import annotations

import csv
import re
from pathlib import Path

# Columns of reference_sources.csv. Every writer of the file uses this list.
CSV_FIELDS = ["common_name", "scientific_name", "source", "type", "region",
              "record", "license", "attribution", "file", "n_clips"]


def safe(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", name).strip("_")


# Only these extensions count as reference clips; an interrupted `<name>.part` does not.
AUDIO_EXTS = (".mp3", ".wav", ".m4a", ".ogg", ".flac")


def species_folder(profile: str, scientific_name: str,
                   clips_root: Path | None = None) -> Path:
    """A species' reference-clip folder: `clips/<profile>/<safe(scientific_name)>`, under
    *clips_root* when given, else the configured clips dir."""
    import config  # imported on use, so importing this module does not load config
    root = (clips_root / profile) if clips_root else config.clips_dir(profile)
    return root / safe(scientific_name)


# Vocalisation categories for Xeno-canto's free-text `type` field, matched by keyword. A
# fragment takes the first matching rule, so specific categories come before song and call.
CATEGORY_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("alarm",      ("alarm", "distress", "scold", "mobbing")),
    ("begging",    ("begging", "beg ")),
    ("contact",    ("contact",)),
    ("flight",     ("flight",)),
    ("duet",       ("duet", "antiphonal")),
    ("mimicry",    ("mimic", "imitation", "imitating")),
    ("mechanical", ("drum", "wing", "bill clap", "clap", "percussi")),
    ("subsong",    ("subsong", "sub-song", "sub song")),
    ("dawn song",  ("dawn song", "dawn-song")),
    ("song",       ("song", "singing")),
    ("call",       ("call", "note")),
]
GENERIC_CATEGORIES = {"call", "song"}


def categorise(raw_type: str) -> set[str]:
    """The vocalisation categories in one Xeno-canto `type` string, empty when nothing matches."""
    text = (raw_type or "").lower()
    if not text.strip():
        return set()
    found = set()
    # Spaces do not split a fragment, so a multi-word phrase takes its first matching rule.
    for frag in (f.strip() for f in text.replace(";", ",").replace("/", ",").split(",")):
        if not frag:
            continue
        for name, keywords in CATEGORY_RULES:
            if any(k in frag for k in keywords):
                found.add(name)
                break
    return found


def reference_audio(folder: Path) -> list[Path]:
    """The on-disk reference clips in a species folder (excludes the sidecars)."""
    return sorted(p for p in folder.glob("_REFERENCE_*")
                  if p.suffix.lower() in AUDIO_EXTS)


# Columns of `_REFERENCE_credits.csv`, one row per clip. `trimmed`, `trim_start_s` and
# `source_length_s` place a trimmed clip in its source. A blank `trimmed` means unknown.
CLIP_CREDIT_FIELDS = ["file", "attribution", "license", "record", "source",
                      "trimmed", "trim_start_s", "source_length_s"]


def write_clip_credits(folder: Path, rows: list[dict]) -> int:
    """Write `_REFERENCE_credits.csv` from the *rows* whose `file` is a clip in *folder*, in
    order. Returns the number written."""
    on_disk = {p.name for p in reference_audio(folder)}
    kept = [r for r in rows if r.get("file") in on_disk]
    with (folder / "_REFERENCE_credits.csv").open("w", newline="", encoding="utf-8") as cf:
        w = csv.DictWriter(cf, fieldnames=CLIP_CREDIT_FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(kept)
    return len(kept)


def is_no_derivatives(licence: str | None) -> bool:
    """True if *licence* is a Creative Commons no-derivatives (ND) licence, given as a CC
    URL, a licence code or the licence name."""
    text = (licence or "").lower()
    if "noderiv" in text.replace(" ", "").replace("-", ""):   # NoDerivatives / NoDerivs
        return True
    return "nd" in re.split(r"[^a-z0-9]+", text)


def write_sidecar(folder: Path, row: dict) -> None:
    """Write `_REFERENCE_source.txt` in a species' reference folder, one labelled line per
    field. parse_sidecar() reads the lines back by label, so a label change goes in both."""
    lines = [
        f"Species: {row.get('common_name', '')} ({row.get('scientific_name', '')})",
        f"Source: {row.get('source', '')}",
        f"Type: {row.get('type', '')}",
        f"Region: {row.get('region', '')}",
        f"Record: {row.get('record', '')}",
        f"Licence: {row.get('license', '')}",
        f"Attribution: {row.get('attribution', '')}",
    ]
    if row.get("n_clips"):
        lines.append(f"Clips: {row['n_clips']}")
    (folder / "_REFERENCE_source.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")


def parse_sidecar(folder: Path) -> dict | None:
    """Rebuild a canonical CSV row from a folder's sidecar and its on-disk clip; None if
    either is missing."""
    side = folder / "_REFERENCE_source.txt"
    audio = reference_audio(folder)
    if not side.exists() or not audio:
        return None
    text = side.read_text(encoding="utf-8")

    def line(label: str) -> str:
        m = re.search(rf"^{label}:[ \t]*(.*)$", text, re.M)
        return m.group(1).strip() if m else ""

    sp = line("Species")
    m = re.match(r"(.*?)\s*\(([^)]*)\)\s*$", sp)
    common, sci = (m.group(1).strip(), m.group(2).strip()) if m else (sp, "")

    source = line("Source")
    rtype, region = line("Type"), line("Region")
    record, license_, attribution = line("Record"), line("Licence"), line("Attribution")

    cm = re.match(r"(\d+)", line("Clips"))
    return {"common_name": common, "scientific_name": sci, "source": source,
            "type": rtype, "region": region, "record": record,
            "license": license_, "attribution": attribution,
            "file": audio[0].name, "n_clips": cm.group(1) if cm else ""}


def write_manifest(csv_path: Path, fresh: list[dict], skipped: set[str],
                   clips_root: Path) -> int:
    """Write reference_sources.csv covering every species that has a reference: this
    run's *fresh* rows replace the prior CSV's, and a *skipped* species missing from the
    CSV is rebuilt from its sidecar. Returns the row count written."""
    rows: dict[str, dict] = {}
    if csv_path.exists():
        with csv_path.open(newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                rows[row.get("scientific_name", "")] = row
    for sci in skipped:
        if sci in rows:
            continue
        row = parse_sidecar(clips_root / safe(sci))
        if row:
            rows[sci] = row
    for row in fresh:
        rows[row["scientific_name"]] = row
    rows.pop("", None)
    ordered = sorted(rows.values(),
                     key=lambda r: (r.get("common_name") or "").lower())
    if not ordered:
        return 0
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=CSV_FIELDS, restval="",
                           extrasaction="ignore")
        w.writeheader()
        w.writerows(ordered)
    return len(ordered)
