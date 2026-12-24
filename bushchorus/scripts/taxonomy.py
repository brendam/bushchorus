"""Scientific-name helpers for the pipeline scripts.

Name aliases map a Perch label to the name external sources index the species under
(config.name_aliases_path). The common-name lookup is the species_common.csv file
(config.species_common_path), which step06_reference_calls.py and
step10_conservation_status.py fill with the names they find.

Each reader skips the header row and any row whose first cell starts with "#".
A missing file reads as an empty dict.
"""
from __future__ import annotations

import csv
from pathlib import Path


# --- name aliases (name_aliases.csv) ------------------------------------------
def load_aliases(path: Path) -> dict[str, str]:
    """The search name for each Perch label in a name_aliases.csv file."""
    out: dict[str, str] = {}
    if path.exists():
        with path.open(newline="", encoding="utf-8") as f:
            reader = csv.reader(f)
            next(reader, None)
            for row in reader:
                if len(row) >= 2 and row[0] and not row[0].lstrip().startswith("#") and row[1]:
                    out[row[0].strip()] = row[1].strip()
    return out


def resolve_search_name(name: str, aliases: dict[str, str]) -> str:
    """The name to query external sources with: the alias if one exists, else *name*."""
    return aliases.get(name, name)


# --- common names (species_common.csv) ----------------------------------------
def needs_common(common_name: str | None, scientific_name: str) -> bool:
    """True when a species has no usable common name (blank, or the scientific name)."""
    return not common_name or common_name == scientific_name


def display_name(scientific_name: str, common_name: str | None,
                 overrides: dict[str, str], lookup: dict[str, str]) -> str:
    """Display name of a species: the override, else the stored common name, else the lookup's,
    else the scientific name. The review app's db.display_name_for() returns the same name."""
    if scientific_name in overrides:
        return overrides[scientific_name]
    if common_name and not needs_common(common_name, scientific_name):
        return common_name
    return lookup.get(scientific_name, scientific_name)


def read_common_lookup(path: Path) -> dict[str, str]:
    """Common names keyed by scientific name, read from a species_common.csv file.

    A row with a blank common name is omitted and its species counts as absent."""
    out: dict[str, str] = {}
    if path.exists():
        with path.open(newline="", encoding="utf-8") as f:
            reader = csv.reader(f)
            next(reader, None)
            for row in reader:
                if len(row) >= 2 and row[0].strip() and not row[0].lstrip().startswith("#") \
                        and row[1].strip():
                    out[row[0].strip()] = row[1].strip()
    return out


def write_common_lookup(path: Path, mapping: dict[str, str]) -> None:
    """Write *mapping* to a species_common.csv file, sorted by scientific name."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["scientific_name", "common_name"])
        for sci in sorted(mapping):
            w.writerow([sci, mapping[sci]])


def merge_common_lookup(existing: dict[str, str], updates: dict[str, str]) -> dict[str, str]:
    """*existing* with each non-empty name in *updates* applied over it."""
    out = dict(existing)
    for sci, common in updates.items():
        if common:
            out[sci] = common
    return out
