"""Tests for the per-file AudioMoth UTC offset in am_meta.

One deployment folder can hold recordings made at different device offsets.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import am_meta

MEL = ZoneInfo("Australia/Melbourne")

# AudioMoth `Recorded at` comments at UTC+10 and UTC. _wav() writes one after a stub RIFF
# header, inside the bytes read_comment() scans.
WINTER = "Recorded at 06:00:00 15/06/2024 (UTC+10) by AudioMoth 24 at medium gain."
SPRING = "Recorded at 09:52:05 01/11/2024 (UTC) by AudioMoth 24 at medium gain."


def _wav(path: Path, comment: str) -> Path:
    path.write_bytes(b"RIFF\x00\x00\x00\x00WAVEfmt " + comment.encode("latin1"))
    return path


def test_file_offset_is_per_file(tmp_path):
    w = _wav(tmp_path / "20240615_060000.WAV", WINTER)
    s = _wav(tmp_path / "20241101_095205.WAV", SPRING)
    assert am_meta.file_offset_hours(w) == 10   # winter device clock = UTC+10
    assert am_meta.file_offset_hours(s) == 0    # spring device clock = UTC


def test_spring_file_not_shifted_by_winter_offset(tmp_path):
    """A file whose comment says UTC localises at offset 0."""
    s = _wav(tmp_path / "20241101_095205.WAV", SPRING)
    off = am_meta.file_offset_hours(s)
    local = am_meta.filename_to_local(datetime(2024, 11, 1, 9, 52, 5), off, MEL)
    assert local.isoformat() == "2024-11-01T20:52:05+11:00"


def test_missing_or_uncommented_file_uses_default(tmp_path):
    assert am_meta.file_offset_hours(tmp_path / "nope.WAV", default=10) == 10
    noc = tmp_path / "nocomment.WAV"
    noc.write_bytes(b"RIFF\x00\x00WAVEfmt no comment here")
    assert am_meta.file_offset_hours(noc, default=7) == 7


def test_parse_comment_reads_an_offset_with_minutes():
    for text, hours in (("(UTC+9:30)", 9.5), ("(UTC-3:30)", -3.5), ("(UTC+5:45)", 5.75),
                        ("(UTC-0:30)", -0.5), ("(UTC+10)", 10), ("(UTC-5)", -5), ("(UTC)", 0)):
        recorded, off = am_meta.parse_comment(
            f"Recorded at 06:00:00 15/06/2024 {text} by AudioMoth 24 at medium gain.")
        assert off == hours
        assert recorded is not None
        assert recorded.utcoffset() == timedelta(hours=hours)


def test_half_hour_file_localises_and_falls_back(tmp_path, capsys):
    adl = ZoneInfo("Australia/Adelaide")
    w = _wav(tmp_path / "20240615_060000.WAV",
             "Recorded at 06:00:00 15/06/2024 (UTC+9:30) by AudioMoth 24 at medium gain.")
    off = am_meta.file_offset_hours(w)
    assert off == 9.5
    local = am_meta.filename_to_local(datetime(2024, 6, 15, 6, 0, 0), off, adl)
    assert local.isoformat() == "2024-06-15T06:00:00+09:30"
    assert am_meta.deployment_offset_hours(tmp_path) == 9.5
    assert am_meta.file_offset_hours(tmp_path / "nope.WAV", default=9.5) == 9.5
    assert "using offset +9.5h" in capsys.readouterr().err


def test_file_offset_is_read_where_file_details_have_no_block_count(tmp_path, monkeypatch):
    w = _wav(tmp_path / "20240615_060000.WAV", WINTER)
    monkeypatch.setattr(Path, "stat", lambda self, **k: SimpleNamespace(st_size=100))
    assert am_meta.file_offset_hours(w) == 10
