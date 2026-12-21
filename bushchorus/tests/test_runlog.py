"""Tests for the run log and perf log helpers."""
from __future__ import annotations

import logging
import re
from datetime import datetime

import pytest

import runlog


@pytest.fixture(autouse=True)
def _clean_root_logger():
    """Each test starts and ends with a clean root logger (setup_logging mutates it)."""
    root = logging.getLogger()
    saved = root.handlers[:]
    root.handlers = []
    yield
    for h in root.handlers:
        h.close()
    root.handlers = saved


# ── fmt_hms ────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("secs,expected", [
    (0, "0h00m00s"),
    (59, "0h00m59s"),
    (90, "0h01m30s"),
    (3661, "1h01m01s"),
    (23760, "6h36m00s"),
])
def test_fmt_hms(secs, expected):
    assert runlog.fmt_hms(secs) == expected


# ── count_results ──────────────────────────────────────────────────────────
def test_count_results_counts_only_result_csvs(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    (out / "a.Perch.results.csv").write_text("")
    (out / "b.BirdNET.results.csv").write_text("")
    (out / "notes.txt").write_text("")
    (out / "summary.csv").write_text("")          # csv but not *.results.csv
    assert runlog.count_results(out) == 2


def test_count_results_missing_dir_is_zero(tmp_path):
    assert runlog.count_results(tmp_path / "does-not-exist") == 0


# ── log_perf ───────────────────────────────────────────────────────────────
def test_log_perf_writes_header_once_then_rows(tmp_path):
    pf = tmp_path / "perf.csv"
    row = {k: "x" for k in runlog.PERF_FIELDS}
    runlog.log_perf(row, perf_log=pf)
    runlog.log_perf(row, perf_log=pf)
    lines = pf.read_text().splitlines()
    assert lines[0] == ",".join(runlog.PERF_FIELDS)
    assert len(lines) == 3


# ── setup_logging ──────────────────────────────────────────────────────────
def test_setup_logging_single_dep_filename(tmp_path):
    when = datetime(2026, 6, 21, 5, 25, 0)
    path = runlog.setup_logging("perch", ["site-a/loc-2"],
                                when=when, log_dir=tmp_path)
    assert path == tmp_path / "perch_site-a_loc-2_20260621-052500.log"
    assert path.exists()


def test_setup_logging_multi_dep_is_batch(tmp_path):
    when = datetime(2026, 6, 21, 5, 25, 0)
    path = runlog.setup_logging("perch", ["a/b", "c/d"], when=when, log_dir=tmp_path)
    assert path.name == "perch_batch_20260621-052500.log"


def test_setup_logging_emits_standard_timestamped_lines(tmp_path):
    path = runlog.setup_logging("perch", ["s/d"], log_dir=tmp_path)
    logging.getLogger("anything").info("hello world")
    text = path.read_text()
    # `YYYY-mm-dd HH:MM:SS LEVEL   message`
    assert re.search(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} +INFO +hello world", text)


def test_the_run_log_keeps_the_last_state_of_a_redrawn_line(tmp_path, monkeypatch, capsys):
    import sys
    monkeypatch.setattr(runlog, "LOG_DIR", tmp_path)
    with runlog.console_log("run") as path:
        print("start")
        for text in ("\rDownloading:  10%", "\rDownloading:  55%", "\rDownloa",
                     "ding: 100%\r\n", "next\n", "\rhalf: 40%"):
            sys.stdout.write(text)
    assert path.read_text() == "start\nDownloading: 100%\nnext\nhalf: 40%\n"
    assert "Downloading:  55%" in capsys.readouterr().out
