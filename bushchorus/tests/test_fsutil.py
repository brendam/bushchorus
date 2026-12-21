"""Tests for the atomic file writes in fsutil and the writers that use them.

A failed rename is simulated by patching fsutil.os.replace to raise.
"""
from __future__ import annotations

import csv
import json
import os
from pathlib import Path

import pytest

import fsutil
import netfetch
import step03_aggregate as agg

# ───────────────────────────── atomic_write ──────────────────────────────────

def test_success_writes_content_and_leaves_no_temp(tmp_path):
    dest = tmp_path / "out.txt"
    fsutil.atomic_write(dest, "hello\n")
    assert dest.read_text() == "hello\n"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["out.txt"]


def test_bytes_payload_is_written_verbatim(tmp_path):
    dest = tmp_path / "out.bin"
    fsutil.atomic_write(dest, b"\x00\x01\xff")
    assert dest.read_bytes() == b"\x00\x01\xff"


def test_text_is_written_utf8(tmp_path):
    dest = tmp_path / "out.txt"
    fsutil.atomic_write(dest, "Ninox strenua — powerful owl\n")
    assert dest.read_bytes() == "Ninox strenua — powerful owl\n".encode("utf-8")


def test_parent_directories_are_created(tmp_path):
    dest = tmp_path / "a" / "b" / "out.txt"
    fsutil.atomic_write(dest, "x")
    assert dest.read_text() == "x"


def test_temp_is_a_sibling_so_the_rename_is_same_filesystem(tmp_path, monkeypatch):
    dest = tmp_path / "sub" / "out.txt"
    seen = {}

    real_replace = os.replace

    def spy(src, dst):
        seen["src"] = Path(src)
        seen["dst"] = Path(dst)
        return real_replace(src, dst)

    monkeypatch.setattr(fsutil.os, "replace", spy)
    fsutil.atomic_write(dest, "x")
    assert seen["src"].parent == dest.parent
    assert seen["src"].name == "out.txt.part"


def test_failure_leaves_original_untouched_and_no_temp(tmp_path, monkeypatch):
    dest = tmp_path / "out.txt"
    dest.write_text("ORIGINAL\n")

    def boom(src, dst):
        raise OSError("simulated rename failure")

    monkeypatch.setattr(fsutil.os, "replace", boom)
    with pytest.raises(OSError):
        fsutil.atomic_write(dest, "NEW\n")
    assert dest.read_text() == "ORIGINAL\n"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["out.txt"]


def test_failure_during_encoding_leaves_no_temp(tmp_path):
    dest = tmp_path / "out.txt"
    dest.write_text("ORIGINAL\n")
    with pytest.raises(UnicodeEncodeError):
        fsutil.atomic_write(dest, "\ud800")     # lone surrogate: cannot be UTF-8 encoded
    assert dest.read_text() == "ORIGINAL\n"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["out.txt"]


def test_custom_suffix_is_honoured(tmp_path, monkeypatch):
    dest = tmp_path / "out.txt"
    seen = {}
    real_replace = os.replace
    monkeypatch.setattr(fsutil.os, "replace",
                        lambda s, d: (seen.update(src=Path(s)), real_replace(s, d))[1])
    fsutil.atomic_write(dest, "x", suffix=".tmp")
    assert seen["src"].name == "out.txt.tmp"


# ───────────────────────────── atomic_write_json ─────────────────────────────

def test_atomic_write_json_matches_json_dumps_indent_1(tmp_path):
    payload = {"recordings": [{"id": "1", "en": "Test Bird"}], "numRecordings": "1"}
    dest = tmp_path / "body.json"
    fsutil.atomic_write_json(dest, payload)
    assert dest.read_bytes() == json.dumps(payload, indent=1).encode("utf-8")


# ───────────────────────── netfetch.write_raw_json ───────────────────────────

def test_write_raw_json_matches_json_dumps_indent_1(tmp_path):
    """The bytes netfetch.write_raw_json() writes match the stored raw API bodies."""
    payload = {"recordings": [{"id": "42", "en": "Grey Shrikethrush", "also": []}],
               "_query": "gen:Colluricincla sp:harmonica",
               "_url": "https://xeno-canto.org/api/3/recordings?key=<redacted>"}
    dest = tmp_path / "Colluricincla_harmonica__xc-v3-australia.json"
    netfetch.write_raw_json(dest, payload)
    assert dest.read_bytes() == json.dumps(payload, indent=1).encode("utf-8")
    assert sorted(p.name for p in tmp_path.iterdir()) == [dest.name]


def test_write_raw_json_failure_leaves_no_part_file(tmp_path, monkeypatch):
    dest = tmp_path / "body.json"
    dest.write_text('{"old": true}')
    monkeypatch.setattr(fsutil.os, "replace",
                        lambda s, d: (_ for _ in ()).throw(OSError("boom")))
    with pytest.raises(OSError):
        netfetch.write_raw_json(dest, {"new": True})
    assert dest.read_text() == '{"old": true}'
    assert sorted(p.name for p in tmp_path.iterdir()) == ["body.json"]


# ─────────────────────── step03_aggregate detections.csv ─────────────────────

ROWS = [
    {"site": "site-a", "location": "loc-1", "file": "x.WAV",
     "common_name": "Little Raven", "confidence": 0.95, "lat": "", "lon": ""},
    {"site": "site-a", "location": "loc-1", "file": "y.WAV",
     "common_name": 'Quoted, "Name"', "confidence": 0.99, "lat": -36.76, "lon": 144.28},
]
COLS = list(ROWS[0].keys())


def _expected_csv_text():
    """The CSV text csv.DictWriter produces for ROWS."""
    import io
    buf = io.StringIO(newline="")
    w = csv.DictWriter(buf, fieldnames=COLS)
    w.writeheader()
    w.writerows(ROWS)
    return buf.getvalue()


def test_aggregate_csv_bytes_match_the_dictwriter_output(tmp_path):
    dest = tmp_path / "detections.csv"
    agg.write_detections_csv(dest, ROWS, COLS)
    assert dest.read_bytes() == _expected_csv_text().encode("utf-8")
    # round-trips through csv, quoting and embedded commas intact
    with dest.open(newline="") as f:
        back = list(csv.DictReader(f))
    assert [r["common_name"] for r in back] == ["Little Raven", 'Quoted, "Name"']


def test_aggregate_csv_leaves_no_part_file(tmp_path):
    dest = tmp_path / "detections.csv"
    agg.write_detections_csv(dest, ROWS, COLS)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["detections.csv"]


def test_aggregate_csv_failure_leaves_the_previous_export_intact(tmp_path, monkeypatch):
    dest = tmp_path / "detections.csv"
    dest.write_text("previous,export\n1,2\n")
    monkeypatch.setattr(fsutil.os, "replace",
                        lambda s, d: (_ for _ in ()).throw(OSError("boom")))
    with pytest.raises(OSError):
        agg.write_detections_csv(dest, ROWS, COLS)
    assert dest.read_text() == "previous,export\n1,2\n"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["detections.csv"]
