"""Tests for the AudioMoth file-name parser in am_meta."""
from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import am_meta
import step01_inventory as inv

MEL = ZoneInfo("Australia/Melbourne")


# ---------------------------------------------------------------- parse_filename_naive

def test_standard_audiomoth_name():
    assert am_meta.parse_filename_naive("20241025_141435.WAV") == \
        datetime(2024, 10, 25, 14, 14, 35)


def test_lowercase_extension_and_bare_stem():
    assert am_meta.parse_filename_naive("20241025_141435.wav") == \
        datetime(2024, 10, 25, 14, 14, 35)
    assert am_meta.parse_filename_naive("20241025_141435") == \
        datetime(2024, 10, 25, 14, 14, 35)


def test_triggered_t_suffix():
    """AudioMoth appends `T` to amplitude-triggered recordings."""
    assert am_meta.parse_filename_naive("20241025_141435T.WAV") == \
        datetime(2024, 10, 25, 14, 14, 35)


def test_adhoc_name():
    assert am_meta.parse_filename_naive("2022-08-21-1050-bird-call.wav") == \
        datetime(2022, 8, 21, 10, 50)


def test_non_matching_names_return_none():
    for bad in ("not-a-date.WAV", "no-date.WAV", "CONFIG.TXT", "",
                "20241332_141435.WAV", "20250314_1050.wav", "20250314_10501.wav",
                "2025-03-14-105.wav"):
        assert am_meta.parse_filename_naive(bad) is None, bad


# ---------------------------------------------------------------- filename_start_time

def test_filename_start_time_from_comment_shifts_offset():
    got = am_meta.filename_start_time("20241101_095205.WAV", 0, "from-comment", MEL)
    want = datetime(2024, 11, 1, 9, 52, 5, tzinfo=timezone.utc).astimezone(MEL)
    assert got is not None and got == want
    assert got.hour == 20                       # UTC filename → AEDT


def test_filename_start_time_local_attaches_zone():
    got = am_meta.filename_start_time("2022-08-21-1050-bird-call.wav", 0, "local", MEL)
    assert got is not None
    assert got.hour == 10 and got.tzinfo == MEL


def test_filename_start_time_none_when_unparseable():
    assert am_meta.filename_start_time("no-date.WAV", 0, "local", MEL) is None


# -------------------------------------------- step01_inventory's wrapper matches the parser

def test_01_parse_start_time_accepts_a_triggered_name():
    name = "20241025_141435T.WAV"
    dt01, ok01 = inv.parse_start_time(name, 0, "from-comment", MEL)
    assert ok01 is True
    assert dt01 == am_meta.filename_start_time(name, 0, "from-comment", MEL)


def test_01_parse_start_time_matches_am_meta_across_the_population():
    for name in ("20241025_141435.WAV", "20241025_141435T.WAV",
                 "2022-08-21-1050-bird-call.wav", "not-a-date.WAV"):
        dt01, ok01 = inv.parse_start_time(name, 0, "local", MEL)
        dt = am_meta.filename_start_time(name, 0, "local", MEL)
        assert dt01 == dt, name
        assert ok01 == (dt is not None), name
