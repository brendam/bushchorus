#!/usr/bin/env python
"""Reviewer verdicts on reference recordings, and the check that a verdict still describes
the clip it was given on.

reference_rejects.csv holds both verdicts, keyed on (source, id): a `reject` removes a
recording from every species' fetch, and a `keep` pins it into its species' fetch across a
re-fetch. A verdict records the clip it was given on (PROVENANCE_FIELDS), and
check_provenance() compares that with the clip now on disk.
"""
from __future__ import annotations

import csv
import sys
from pathlib import Path

# Adds the bushchorus root and scripts/ to sys.path for these imports when the module is
# loaded by file location.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from references import safe

# The verdict table's columns. The first seven are the verdict. PROVENANCE_FIELDS record
# the clip it was given on: a verdict keys on (source, id), so without them it would carry
# over to new audio under the same catalogue number.
PROVENANCE_FIELDS = ["clip_file", "source_length_s"]
REJECT_FIELDS = ["scientific_name", "source", "id", "verdict", "reviewer", "date",
                 "reason"] + PROVENANCE_FIELDS


def load_verdicts(path: Path) -> list[dict]:
    """Every row of the verdict table at *path*, or [] when there is none. Reverse a
    verdict by changing it and keeping the row, so the reason and date stay."""
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def _key(row: dict) -> tuple[str, str]:
    return ((row.get("source") or "").strip(), (row.get("id") or "").strip())


def _verdict(row: dict) -> str:
    return (row.get("verdict") or "").strip().lower()


def rejects_from(rows: list[dict]) -> set[tuple[str, str]]:
    """The (source, id) keys with a `reject` verdict, which apply to every species."""
    return {_key(r) for r in rows if _verdict(r) == "reject"}


def pins_from(rows: list[dict],
              checked: list[dict] | None = None) -> dict[str, list[tuple[str, str]]]:
    """The `keep` recordings for each species, in table order. A reject on the same
    recording overrides its keep. With *checked* (from check_provenance), a pin whose clip is
    mismatched or missing is dropped, and one with unknown provenance still pins."""
    blocked = {(r["scientific_name"], r["source"], r["id"]) for r in (checked or [])
               if r["status"] in ("mismatch", "missing")}
    rejected = rejects_from(rows)
    out: dict[str, list[tuple[str, str]]] = {}
    for r in rows:
        sci = (r.get("scientific_name") or "").strip()
        key = _key(r)
        if _verdict(r) != "keep" or not sci or key in rejected:
            continue
        if (sci, key[0], key[1]) in blocked:
            continue
        out.setdefault(sci, [])
        if key not in out[sci]:
            out[sci].append(key)
    return out


def _roots(clips_root) -> list[Path]:
    """*clips_root* as a list: one tree, or one per profile. A species can have clips
    under more than one profile's tree, so every tree is searched."""
    return [clips_root] if isinstance(clips_root, Path) else list(clips_root)


def _clip_row(clips_root, scientific_name: str, source: str,
              rec_id: str) -> tuple[Path, dict | None]:
    """The species folder and credits row for a recording, from the first clip tree that
    has one. No match gives the first tree's species folder and None."""
    roots = _roots(clips_root)
    marker = f"_{source}{rec_id}_"
    for root in roots:
        folder = root / safe(scientific_name)
        path = folder / "_REFERENCE_credits.csv"
        if not path.exists():
            continue
        with path.open(newline="", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                if marker in (row.get("file") or ""):
                    return folder, row
    return roots[0] / safe(scientific_name), None


def provenance_for(clips_root, scientific_name: str, source: str,
                   rec_id: str) -> dict:
    """PROVENANCE_FIELDS for a recording's current clip, from its credits row. All blank
    when it has no clip."""
    _folder, row = _clip_row(clips_root, scientific_name, source, rec_id)
    if not row:
        return {f: "" for f in PROVENANCE_FIELDS}
    out = {f: (row.get(f) or "").strip() for f in PROVENANCE_FIELDS}
    out["clip_file"] = (row.get("file") or "").strip()
    return out


def _same_value(recorded: str, current: str) -> bool:
    """Whether a recorded provenance value equals the current one: numerically when both
    parse, otherwise ignoring case."""
    a, b = recorded.strip(), current.strip()
    try:
        return float(a) == float(b)
    except ValueError:
        return a.lower() == b.lower()


def check_provenance(rows: list[dict], clips_root) -> list[dict]:
    """One result per verdict row, with a `status`: `ok` (the clip matches what was
    recorded), `mismatch` (it has changed), `missing` (the recorded clip is gone) or
    `unknown` (nothing was recorded, or a field was left blank). `unknown` is never `ok`."""
    out = []
    for row in rows:
        sci = (row.get("scientific_name") or "").strip()
        source, rec_id = _key(row)
        rec = {f: (row.get(f) or "").strip() for f in PROVENANCE_FIELDS}
        res = {"scientific_name": sci, "source": source, "id": rec_id,
               "verdict": _verdict(row)}
        if not any(rec.values()):
            out.append({**res, "status": "unknown",
                        "message": "no record of what was heard"})
            continue
        folder, cur_row = _clip_row(clips_root, sci, source, rec_id)
        if not rec["clip_file"] or not (folder / rec["clip_file"]).exists():
            out.append({**res, "status": "missing",
                        "message": f"{rec['clip_file'] or '(no clip_file)'} is not in "
                                   f"{folder.parent.name}/{folder.name}/"})
            continue
        cur = {f: (cur_row.get(f) or "").strip() for f in PROVENANCE_FIELDS} if cur_row \
            else {f: "" for f in PROVENANCE_FIELDS}
        diffs, unknowns = [], []
        for f in PROVENANCE_FIELDS[1:]:              # clip_file already resolved above
            if not rec[f] and not cur[f]:
                continue
            if not rec[f]:
                unknowns.append(f)
            elif not _same_value(rec[f], cur[f]):
                diffs.append(f"{f}: heard {rec[f] or '(blank)'}, now {cur[f] or '(blank)'}")
        if diffs:
            out.append({**res, "status": "mismatch", "message": "; ".join(diffs)})
        elif unknowns:
            out.append({**res, "status": "unknown",
                        "message": "not recorded: " + ", ".join(unknowns)})
        else:
            out.append({**res, "status": "ok", "message": "unchanged"})
    return out


def report_provenance(checked: list[dict]) -> None:
    """Print the provenance check, worst status first, with `unknown` counted apart from
    `ok`."""
    order = {"mismatch": 0, "missing": 1, "unknown": 2, "ok": 3}
    mark = {"mismatch": "✗", "missing": "✗", "unknown": "?", "ok": "✓"}
    for r in sorted(checked, key=lambda r: (order[r["status"]], r["scientific_name"])):
        print(f"  {mark[r['status']]} {r['status']:9} {r['source']}{r['id']:<8} "
              f"{r['verdict']:6} {r['scientific_name']:32} {r['message']}")
    counts = {s: sum(1 for r in checked if r["status"] == s) for s in order}
    print(f"\n{len(checked)} verdict(s): {counts['ok']} unchanged, "
          f"{counts['mismatch']} changed since the verdict, {counts['missing']} clip gone, "
          f"{counts['unknown']} with nothing recorded.")
    if counts["mismatch"] or counts["missing"]:
        print("A changed or missing clip is NOT pinned — re-listen and re-record the "
              "verdict, or the row describes audio nobody has verified.")
    if counts["unknown"]:
        print("'unknown' means the row predates the provenance columns: it still pins, but "
              "nothing verifies it. Re-record those verdicts as they are re-listened to.")


def split_pinned(cands: list[dict],
                 pins: list[tuple[str, str]]) -> tuple[list[dict], list[tuple[str, str]]]:
    """The candidates matching *pins*, in pin order, and the pins no candidate matches.
    Ids are compared as strings."""
    by_key = {(c.get("source", ""), str(c.get("id", ""))): c for c in cands}
    found = [by_key[p] for p in pins if p in by_key]
    absent = [p for p in pins if p not in by_key]
    return found, absent
