"""Tests for the reference-verdict provenance report."""
from __future__ import annotations

import csv
import sqlite3
import sys
from pathlib import Path

import reference_verdicts
import references
import step06_reference_calls as mod

SA = "https://creativecommons.org/licenses/by-nc-sa/4.0/"


def checked(status, sci, *, source="XC", rec_id="1", verdict="keep", message="msg"):
    """One check_provenance() result row."""
    return {"status": status, "source": source, "id": rec_id, "verdict": verdict,
            "scientific_name": sci, "message": message}


# ============================================================ report_provenance: the print

def test_report_orders_worst_first_and_marks_each_status(capsys):
    """Rows print worst status first. The names sort opposite to the statuses, so a sort on
    scientific name alone fails this test."""
    reference_verdicts.report_provenance([
        checked("ok", "Aaa aaa", rec_id="4"),
        checked("unknown", "Mmm mmm", rec_id="3", verdict="reject"),
        checked("missing", "Nnn nnn", rec_id="2"),
        checked("mismatch", "Zzz zzz", rec_id="1"),
    ])
    lines = [ln for ln in capsys.readouterr().out.splitlines() if ln.strip()]
    assert [ln.split()[0] for ln in lines[:4]] == ["✗", "✗", "?", "✓"]
    assert [ln.split()[1] for ln in lines[:4]] == \
        ["mismatch", "missing", "unknown", "ok"]
    assert [ln.split()[2] for ln in lines[:4]] == ["XC1", "XC2", "XC3", "XC4"]


def test_report_sorts_by_name_within_one_status(capsys):
    """Within one status, rows order by scientific name."""
    reference_verdicts.report_provenance([
        checked("mismatch", "Zzz zzz", rec_id="1"),
        checked("mismatch", "Aaa aaa", rec_id="2"),
    ])
    lines = [ln for ln in capsys.readouterr().out.splitlines() if ln.strip()]
    assert [ln.split()[2] for ln in lines[:2]] == ["XC2", "XC1"]


def test_report_counts_each_status_separately(capsys):
    """The count line counts `unknown` apart from `ok`."""
    reference_verdicts.report_provenance([
        checked("ok", "Aaa aaa", rec_id="4"),
        checked("unknown", "Mmm mmm", rec_id="3"),
        checked("missing", "Nnn nnn", rec_id="2"),
        checked("mismatch", "Zzz zzz", rec_id="1"),
    ])
    assert ("4 verdict(s): 1 unchanged, 1 changed since the verdict, 1 clip gone, "
            "1 with nothing recorded.") in capsys.readouterr().out


def test_report_warns_about_stale_and_unrecorded_verdicts(capsys):
    """Both paragraphs, because both conditions are present."""
    reference_verdicts.report_provenance([
        checked("mismatch", "Zzz zzz"),
        checked("missing", "Nnn nnn"),
        checked("unknown", "Mmm mmm"),
    ])
    out = capsys.readouterr().out
    assert "A changed or missing clip is NOT pinned" in out
    assert "predates the provenance columns" in out


def test_a_clean_table_prints_neither_warning(capsys):
    """With every row `ok`, the report is the table and the count line only."""
    reference_verdicts.report_provenance([
        checked("ok", "Aaa aaa", rec_id="1"),
        checked("ok", "Bbb bbb", rec_id="2"),
    ])
    out = capsys.readouterr().out
    assert "A changed or missing clip is NOT pinned" not in out
    assert "predates the provenance columns" not in out
    assert "2 verdict(s): 2 unchanged, 0 changed since the verdict, 0 clip gone, " \
           "0 with nothing recorded." in out


# ======================================================= main() --check-verdicts, end to end

def _store(path: Path) -> Path:
    """A detections store at *path* with the two columns main() selects."""
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE detections (scientific_name TEXT, common_name TEXT)")
    con.executemany("INSERT INTO detections VALUES (?, ?)",
                    [("Genus species", "Test Bird"), ("Alia alia", "Other Bird")])
    con.commit()
    con.close()
    return path


def _clip_with_credits(clips_root: Path, sci: str, name: str, extra: dict) -> None:
    """Write an empty reference clip and its credits row into the species folder.
    check_provenance() checks only that the clip file exists."""
    folder = clips_root / references.safe(sci)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_bytes(b"")
    row = {"file": name, "attribution": "R (Xeno-canto XC1), CC", "license": SA,
           "record": "", "source": "XC"}
    row.update(extra)
    references.write_clip_credits(folder, [row])


def _verdict_csv(path: Path, rows: list[dict]) -> Path:
    with path.open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=reference_verdicts.REJECT_FIELDS,
                           extrasaction="ignore", restval="")
        w.writeheader()
        w.writerows(rows)
    return path


def _row(sci, rec_id, v, **extra):
    row = {"scientific_name": sci, "source": "XC", "id": str(rec_id), "verdict": v,
           "reviewer": "Sam", "date": "2026-09-03", "reason": "test"}
    row.update(extra)
    return row


def test_check_verdicts_reports_and_fetches_nothing(tmp_path, monkeypatch, capsys):
    """main() with --check-verdicts prints the provenance report and returns before any
    fetch. The fetchers are stubbed to raise."""

    db = _store(tmp_path / "detections.sqlite")
    clips = tmp_path / "clips"
    (clips / "birds").mkdir(parents=True)
    for profile in mod.config.PROFILES:
        (clips / profile).mkdir(exist_ok=True)

    # ok: clip on disk, sidecar matching the verdict exactly.
    _clip_with_credits(clips / "birds", "Genus species",
                       "_REFERENCE_Genus_species_XC1_1.mp3",
                       {"source_length_s": "60.0"})
    csv_path = _verdict_csv(tmp_path / "reference_rejects.csv", [
        _row("Genus species", 1, "keep",
             clip_file="_REFERENCE_Genus_species_XC1_1.mp3",
             source_length_s="60.0"),
        # missing: a keep whose clip is not in any profile tree.
        _row("Alia alia", 2, "keep", clip_file="_REFERENCE_Alia_alia_XC2_1.mp3",
             source_length_s="30.0"),
        # unknown: a reject with no provenance recorded at all.
        _row("Alia alia", 3, "reject"),
    ])

    monkeypatch.setattr(mod.config, "db_path", lambda profile=None: db)
    monkeypatch.setattr(mod.config, "clips_dir", lambda profile=None: clips / profile)
    monkeypatch.setattr(mod.config, "reference_rejects_path", lambda: csv_path)

    def never(*a, **k):
        raise AssertionError("must not be reached")

    monkeypatch.setattr(mod, "find_references", never)
    monkeypatch.setattr(mod.xc_api, "xeno_canto_v3_reference", never)
    monkeypatch.setattr(mod.netfetch, "download_file", never)
    monkeypatch.setattr(sys, "argv",
                        ["step06_reference_calls.py", "--profile", "birds",
                         "--check-verdicts"])

    assert mod.main() is None, "the branch returns; it must not sys.exit"

    out = capsys.readouterr().out
    assert ("3 verdict(s): 1 unchanged, 0 changed since the verdict, 1 clip gone, "
            "1 with nothing recorded.") in out
    assert "XC1" in out and "XC2" in out and "XC3" in out
