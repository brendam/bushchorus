"""Tests for the perch_infer inference run, with a stand-in model."""
from __future__ import annotations

import csv
import sys
import types
from pathlib import Path

import pandas as pd
import pytest

import perch_infer as pi


# --- a tiny fake model -----------------------------------------------------------
class FakeModel:
    """Stand-in for the Perch model. predict() records each call's paths in `calls` and
    returns frame_for(paths), or one window per path with every class at 0.9."""

    def __init__(self, classes, frame_for=None, calls=None):
        self.classes = list(classes)
        self._frame_for = frame_for
        self.calls = calls if calls is not None else []

    def predict(self, paths, **kwargs):
        self.calls.append(list(paths))
        if self._frame_for is not None:
            return self._frame_for(paths)
        rows, idx = [], []
        for p in paths:
            idx.append((str(p), 0.0, 3.0))
            rows.append({c: 0.9 for c in self.classes})
        return pd.DataFrame(rows, index=pd.MultiIndex.from_tuples(
            idx, names=["file", "start", "end"]))


def _mi(tuples):
    return pd.MultiIndex.from_tuples(tuples, names=["file", "start", "end"])


# ============================ load_allowlist =====================================

def test_load_allowlist_parses_names_comments_and_blanks(tmp_path):
    """Full-line comments, inline comments and blank lines are dropped, and names are trimmed."""
    p = tmp_path / "allow.txt"
    p.write_text(
        "# Australian species allowlist\n"
        "Cacatua galerita\n"
        "\n"
        "  Eolophus roseicapilla  \n"
        "Corvus mellori  # inline comment after the name\n"
        "# another full-line comment\n"
        "   \n"
    )
    got = pi.load_allowlist(p)
    assert got == {"Cacatua galerita", "Eolophus roseicapilla", "Corvus mellori"}
    assert isinstance(got, set)


def test_load_allowlist_none_path_returns_none():
    """A None path returns None, meaning no allowlist."""
    assert pi.load_allowlist(None) is None


def test_load_allowlist_missing_file_returns_none(tmp_path):
    assert pi.load_allowlist(tmp_path / "does_not_exist.txt") is None


def test_load_allowlist_comments_only_returns_none(tmp_path):
    p = tmp_path / "empty_after_strip.txt"
    p.write_text("# just a header\n\n   \n# nothing real here\n")
    assert pi.load_allowlist(p) is None


def test_load_allowlist_empty_file_returns_none(tmp_path):
    p = tmp_path / "empty.txt"
    p.write_text("")
    assert pi.load_allowlist(p) is None


# ========================= scientific_to_common =================================

@pytest.fixture
def labels_dir(monkeypatch, tmp_path):
    """The label-file directory of a stand-in birdnet_analyzer package.
    The scientific_to_common() cache is cleared before and after the test."""
    pkg = tmp_path / "birdnet_analyzer"
    checkpoint = pkg / "checkpoints" / "V2.4"
    checkpoint.mkdir(parents=True)
    mod = types.ModuleType("birdnet_analyzer")
    mod.__file__ = str(pkg / "__init__.py")
    monkeypatch.setitem(sys.modules, "birdnet_analyzer", mod)
    pi.scientific_to_common.cache_clear()
    yield checkpoint
    pi.scientific_to_common.cache_clear()


def test_scientific_to_common_splits_each_label_at_the_first_underscore(labels_dir):
    (labels_dir / "BirdNET_GLOBAL_6K_V2.4_Labels.txt").write_text(
        "Cacatua galerita_Sulphur-crested Cockatoo\n"
        "Engine\n"
        "\n"
        "  Genus species_Name_with_underscore  \n")
    assert pi.scientific_to_common() == {
        "Cacatua galerita": "Sulphur-crested Cockatoo",
        "Genus species": "Name_with_underscore"}


def test_scientific_to_common_without_a_label_file_is_empty(labels_dir):
    assert pi.scientific_to_common() == {}


# ============================== _write_csv ======================================

HEADER = ["Start (s)", "End (s)", "Scientific name", "Common name", "Confidence", "File"]


def _read_csv(dest):
    with open(dest, newline="") as fh:
        return list(csv.reader(fh))


def test_write_csv_writes_header_rows_rounding_and_count(tmp_path):
    """One row per window and species at or above min_conf, start and end rounded to one
    decimal place and confidence to four."""
    dest = tmp_path / "out.csv"
    # The 0.04 s start checks the rounding. The 0.10 score is under min_conf and writes no row.
    df = pd.DataFrame(
        [
            {"Cacatua galerita": 0.91234, "Corvus mellori": 0.55},
            {"Cacatua galerita": 0.10, "Corvus mellori": 0.87655},
        ],
        index=_mi([("rec.wav", 0.04, 3.04), ("rec.wav", 3.0, 6.0)]),
    )
    common = {"Cacatua galerita": "Sulphur-crested Cockatoo",
              "Corvus mellori": "Little Raven"}
    n = pi._write_csv(dest, df, common, min_conf=0.5, wav_path="/data/rec.wav")

    rows = _read_csv(dest)
    assert rows[0] == HEADER
    body = rows[1:]
    assert n == 3
    assert len(body) == 3
    # Rows come in window order, then in column order within a window.
    assert body[0] == ["0.0", "3.0", "Cacatua galerita",
                       "Sulphur-crested Cockatoo", "0.9123", "/data/rec.wav"]
    assert body[1] == ["0.0", "3.0", "Corvus mellori",
                       "Little Raven", "0.55", "/data/rec.wav"]
    assert body[2] == ["3.0", "6.0", "Corvus mellori",
                       "Little Raven", "0.8766", "/data/rec.wav"]


def test_write_csv_interrupted_leaves_no_result_file(tmp_path):
    """A write that stops part-way leaves no file under the result name."""
    dest = tmp_path / "rec.Perch.results.csv"
    df = pd.DataFrame(
        [{"Cacatua galerita": 0.9, "Corvus mellori": 0.9}],
        index=_mi([("rec.wav", 0.0, 5.0)]),
    )

    class Stops(dict):
        def get(self, key, default=None):
            if key == "Corvus mellori":
                raise KeyboardInterrupt
            return default

    with pytest.raises(KeyboardInterrupt):
        pi._write_csv(dest, df, Stops(), min_conf=0.5, wav_path="rec.wav")

    assert not dest.exists()
    assert not list(tmp_path.glob("*.results.csv"))


def test_write_csv_common_name_falls_back_to_scientific(tmp_path):
    dest = tmp_path / "out.csv"
    df = pd.DataFrame(
        [{"Unknownus specius": 0.8}],
        index=_mi([("rec.wav", 0.0, 3.0)]),
    )
    n = pi._write_csv(dest, df, common_names={}, min_conf=0.5, wav_path="rec.wav")
    rows = _read_csv(dest)
    assert n == 1
    assert rows[0] == HEADER
    assert rows[1][2] == "Unknownus specius"      # scientific
    assert rows[1][3] == "Unknownus specius"      # common falls back to scientific


def test_write_csv_empty_frame_header_only_returns_zero(tmp_path):
    """A header-only CSV still marks the WAV done for run_deployment()."""
    dest = tmp_path / "out.csv"
    df = pd.DataFrame([], index=_mi([]))
    n = pi._write_csv(dest, df, common_names={}, min_conf=0.5, wav_path="rec.wav")
    rows = _read_csv(dest)
    assert n == 0
    assert rows == [HEADER]


def test_write_csv_none_frame_header_only_returns_zero(tmp_path):
    dest = tmp_path / "out.csv"
    n = pi._write_csv(dest, None, common_names={}, min_conf=0.5, wav_path="rec.wav")
    rows = _read_csv(dest)
    assert n == 0
    assert rows == [HEADER]


# =============================== _wavs_in =======================================

def test_wavs_in_case_insensitive_sorted_excludes_non_wav(tmp_path):
    (tmp_path / "b.wav").write_bytes(b"x")
    (tmp_path / "a.WAV").write_bytes(b"x")
    (tmp_path / "c.wav").write_bytes(b"x")
    (tmp_path / "notes.txt").write_bytes(b"x")
    (tmp_path / "image.png").write_bytes(b"x")

    got = pi._wavs_in(tmp_path)
    names = [p.name for p in got]
    assert "notes.txt" not in names
    assert "image.png" not in names
    assert names == sorted(names)
    assert set(names) == {"a.WAV", "b.wav", "c.wav"}


def test_wavs_in_lists_a_file_once_when_both_patterns_match_it(tmp_path, monkeypatch):
    """Path.glob is patched to ignore case, as it does on Windows."""
    (tmp_path / "a.wav").write_bytes(b"x")
    (tmp_path / "b.WAV").write_bytes(b"x")
    monkeypatch.setattr(Path, "glob", lambda self, pattern: [
        p for p in self.iterdir() if p.suffix.lower() == ".wav"])
    assert [p.name for p in pi._wavs_in(tmp_path)] == ["a.wav", "b.WAV"]


# ============================== run_deployment ==================================
# A WAV here needs any non-empty bytes. run_deployment() drops a 0-byte file before predict().

def _setup_run(tmp_path, monkeypatch, classes, frame_for=None):
    """Patch perch_infer so run_deployment() uses directories under *tmp_path* and a
    FakeModel."""
    audio = tmp_path / "audio"
    out = tmp_path / "out"
    audio.mkdir()
    out.mkdir()
    dep = {"id": "site-a/loc-1", "site": "site-a",
           "location": "loc-1", "path": "site-a/loc-1"}

    monkeypatch.setattr(pi.config, "deployment_audio_dir", lambda d: audio)
    monkeypatch.setattr(pi.config, "raw_out_dir", lambda d, prof="perch": out)
    monkeypatch.setattr(pi, "scientific_to_common", lambda: {})

    fake = FakeModel(classes, frame_for=frame_for)
    monkeypatch.setattr(pi, "load_model", lambda *a, **k: fake)
    return dep, audio, out, fake


def test_run_deployment_skips_wav_with_existing_result(tmp_path, monkeypatch):
    dep, audio, out, fake = _setup_run(tmp_path, monkeypatch, ["Cacatua galerita"])
    (audio / "rec1.wav").write_bytes(b"RIFFxxxx")
    (audio / "rec2.wav").write_bytes(b"RIFFxxxx")
    # Any existing result CSV marks rec1.wav done.
    (out / "rec1.Perch.results.csv").write_text("Start (s)\n")

    rc = pi.run_deployment(dep, min_conf=0.5)
    assert rc == 0

    predicted = [Path(p).name for call in fake.calls for p in call]
    assert "rec1.wav" not in predicted
    assert "rec2.wav" in predicted


def test_run_deployment_allowlist_filters_off_list_species(tmp_path, monkeypatch):
    # Both species score 0.95 in every window, so only the allowlist can drop one.
    classes = ["Cacatua galerita", "Sturnus vulgaris"]

    def frame_for(paths):
        rows, idx = [], []
        for p in paths:
            idx.append((str(p), 0.0, 3.0))
            rows.append({"Cacatua galerita": 0.95, "Sturnus vulgaris": 0.95})
        return pd.DataFrame(rows, index=pd.MultiIndex.from_tuples(
            idx, names=["file", "start", "end"]))

    dep, audio, out, fake = _setup_run(tmp_path, monkeypatch, classes, frame_for)
    (audio / "rec.wav").write_bytes(b"RIFFxxxx")

    allow = tmp_path / "allow.txt"
    allow.write_text("Cacatua galerita\n")

    rc = pi.run_deployment(dep, min_conf=0.5, allowlist_path=allow)
    assert rc == 0

    result_csv = out / "rec.Perch.results.csv"
    assert result_csv.exists()
    rows = _read_csv(result_csv)
    sci_col = [r[2] for r in rows[1:]]         # 3rd column = Scientific name
    assert "Cacatua galerita" in sci_col
    assert "Sturnus vulgaris" not in sci_col
