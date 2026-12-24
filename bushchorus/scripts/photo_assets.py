"""The species photo manifest (photo_sources.csv): its columns and its writer, used by
step08_species_photos.py."""
from __future__ import annotations

import csv
from pathlib import Path

# Columns of photo_sources.csv, in file order. The webapp reads them by these names.
PHOTO_CSV_FIELDS = ["common_name", "scientific_name", "source", "license",
                    "author", "page_url", "file"]


def write_photo_manifest(csv_path, fresh: list[dict]) -> int:
    """Merge *fresh* rows into photo_sources.csv, one row per scientific_name, and return
    the row count. Leaves the file untouched when there are no rows."""
    csv_path = Path(csv_path)
    rows: dict[str, dict] = {}
    if csv_path.exists():
        with csv_path.open(newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                rows[row.get("scientific_name", "")] = row
    for m in fresh:                                  # This run's row replaces the stored one.
        rows[m["scientific_name"]] = m
    rows.pop("", None)                               # Drops rows with no scientific_name.
    ordered = sorted(rows.values(),
                     key=lambda r: (r.get("common_name") or "").lower())
    if not ordered:
        return 0
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=PHOTO_CSV_FIELDS, restval="",
                           extrasaction="ignore")
        w.writeheader()
        w.writerows(ordered)
    return len(ordered)
