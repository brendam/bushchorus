"""Tests for detector scoring of reference clips."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

import reference_audition
import reference_scoring as rs

_HAVE_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))
needs_ffmpeg = pytest.mark.skipif(not _HAVE_FFMPEG, reason="ffmpeg/ffprobe missing")


# --- audio_duration (real ffprobe) ------------------------------------------------

@needs_ffmpeg
def test_audio_duration_reads_seconds(tmp_path):
    wav = tmp_path / "tone.wav"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
         "sine=frequency=1000:duration=5.0", str(wav)], check=True)
    assert rs.audio_duration(wav) == pytest.approx(5.0, abs=0.15)


def test_audio_duration_is_none_for_a_file_ffprobe_cannot_read(tmp_path):
    bad = tmp_path / "not-audio.mp3"
    bad.write_bytes(b"x")
    assert rs.audio_duration(bad) is None


# --- the Perch path ----------------------------------------------------------------

def test_the_perch_sentinel_routes_to_the_perch_runner_not_the_analyzer(monkeypatch):
    """score_targets sends the PERCH classifier value to _score_perch."""
    monkeypatch.setattr(rs, "_analyze",
                        lambda *a: pytest.fail("Perch must not go through the analyzer"))
    monkeypatch.setattr(rs, "_score_perch", lambda files: {"sentinel": True})
    assert rs.score_targets([(Path("x.mp3"), "Cervus unicolor")], "perch") == {"sentinel": True}


def test_detector_labels():
    assert rs.detector_label("perch") == "Perch"
    assert rs.detector_label(None) == "BirdNET"
    assert rs.detector_label("/models/VicFrogNET.tflite") == "VicFrogNET"


def test_perch_scoring_returns_only_the_target_species(tmp_path, monkeypatch):
    """_score_perch keeps only the target species' column from Perch's output."""
    src = tmp_path / "_REFERENCE_m_1.mp3"
    src.write_bytes(b"x")
    pd = pytest.importorskip("pandas")
    frame = pd.DataFrame(
        {"Cervus unicolor": [0.02, 0.998], "Corvus coronoides": [0.97, 0.10]},
        index=pd.MultiIndex.from_tuples([(str(src), 0.0, 5.0), (str(src), 5.0, 10.0)]))

    class _Model:
        classes = ["Cervus unicolor", "Corvus coronoides"]

        def predict(self, paths, **kw):
            options.update(kw)
            return frame

    options: dict = {}
    monkeypatch.setattr(rs, "_perch_model", lambda: _Model())
    rows = rs._score_perch([(src, "Cervus unicolor")])[src]
    assert "final_clip" in options and options["final_clip"] is None
    assert rows == [(0.0, 5.0, 0.02, "Cervus unicolor"),
                    (5.0, 10.0, 0.998, "Cervus unicolor")]


def test_a_species_perch_does_not_know_gets_no_rows(tmp_path, monkeypatch):
    """A species with no Perch class gets [] without running inference."""
    src = tmp_path / "_REFERENCE_m_1.mp3"
    src.write_bytes(b"x")

    class _Model:
        classes = ["Corvus coronoides"]

        def predict(self, paths, **kw):
            pytest.fail("must not pay for inference on a species Perch cannot name")

    monkeypatch.setattr(rs, "_perch_model", lambda: _Model())
    assert rs._score_perch([(src, "Cervus unicolor")]) == {src: []}


def test_a_model_that_cannot_load_yields_no_result_not_an_empty_one(tmp_path, monkeypatch):
    """A model that fails to load returns {}, which callers read as unscored. A scored file
    with nothing heard is `{path: []}`."""
    src = tmp_path / "_REFERENCE_m_1.mp3"
    src.write_bytes(b"x")

    def boom():
        raise RuntimeError("no weights")

    monkeypatch.setattr(rs, "_perch_model", boom)
    assert rs._score_perch([(src, "Cervus unicolor")]) == {}


# --- detector by taxon ---------------------------------------------------------------
# A reference clip's species is known, so each file is scored by its taxon's detector only.

def test_detector_for_class_maps_taxon_to_model():
    """Each class maps to its detector list, and a species with no class to None."""
    fallback = [None, "vicfrognet.tflite"]
    pick = reference_audition.detector_for_taxon({"Corvus coronoides": "bird",
                                                  "Litoria ewingii": "frog",
                                                  "Cervus unicolor": "mammal",
                                                  "Gryllus sp": "other"}, fallback)
    assert pick("Corvus coronoides") == [None]
    assert pick("Litoria ewingii") == ["vicfrognet.tflite"]
    assert pick("Cervus unicolor") == ["perch"]
    assert pick("Gryllus sp") == ["perch"]
    assert pick("Not in the csv") is None


def test_a_perch_only_audition_uses_the_perch_floor():
    """A Perch-only audition uses PERCH_AUDITION_MIN_CONF. At AUDITION_MIN_CONF, most Perch
    scores on wrong-species recordings count as heard."""
    assert reference_audition.audition_floor(["perch"]) == 0.999
    assert reference_audition.audition_floor([None]) == reference_audition.AUDITION_MIN_CONF
    assert (reference_audition.audition_floor([None, "vicfrognet.tflite"])
            == reference_audition.AUDITION_MIN_CONF)


def test_a_mixed_detector_list_uses_the_general_floor():
    assert (reference_audition.audition_floor([None, "perch"])
            == reference_audition.AUDITION_MIN_CONF)


def test_an_empty_detector_list_uses_the_general_floor():
    assert reference_audition.audition_floor([]) == reference_audition.AUDITION_MIN_CONF


def test_a_frog_has_no_detector_when_no_frog_classifier_is_given():
    pick = reference_audition.detector_for_taxon({"Litoria ewingii": "frog"}, [None, "perch"])
    assert pick("Litoria ewingii") is None


def test_choose_audited_applies_the_given_floor():
    """choose_audited counts a candidate as heard only at or above min_conf."""
    cands = [{"id": "A", "source": "XC"}, {"id": "B", "source": "XC"}]
    scores = {"A": 0.9995, "B": 0.97}
    heard = reference_audition.choose_audited(cands, scores, 1, min_conf=0.999)
    assert [c["id"] for c in heard] == ["A"]
    assert reference_audition.choose_audited(cands, scores, 1, min_conf=0.5)[0]["id"] == "A"


def test_choose_audited_takes_the_lower_ranked_candidate_when_only_it_clears_the_floor():
    cands = [{"id": "A", "source": "XC"}, {"id": "B", "source": "XC"}]
    scores = {"A": 0.97, "B": 0.9995}
    picked = reference_audition.choose_audited(cands, scores, 1, min_conf=0.999)
    assert [c["id"] for c in picked] == ["B"]


# --- the analyser command line -------------------------------------------------------

@pytest.mark.parametrize("classifier", [None, "/models/VicFrogNET.tflite"])
def test_the_analyzer_writes_one_table_per_file_with_a_chosen_model(monkeypatch, tmp_path,
                                                                     classifier):
    seen: list[list[str]] = []
    monkeypatch.setattr(rs.subprocess, "run", lambda cmd, **kw: seen.append(cmd))
    rs._analyze(tmp_path / "in", tmp_path / "out", classifier)
    cmd = seen[0]
    assert "--split_tables" in cmd and "--n_workers" in cmd and "--threads" not in cmd
    if classifier is None:
        assert cmd[cmd.index("--birdnet") + 1] == "2.4"
    else:
        assert "--birdnet" not in cmd and cmd[cmd.index("--classifier") + 1] == classifier


@pytest.mark.parametrize(("cores", "workers"), [(2, "2"), (10, "4"), (None, "1")])
def test_the_analyzer_never_asks_for_more_workers_than_cores(monkeypatch, tmp_path, cores,
                                                             workers):
    seen: list[list[str]] = []
    monkeypatch.setattr(rs.subprocess, "run", lambda cmd, **kw: seen.append(cmd))
    monkeypatch.setattr("os.cpu_count", lambda: cores)
    rs._analyze(tmp_path / "in", tmp_path / "out", None)
    assert seen[0][seen[0].index("--n_workers") + 1] == workers


# --- a failed run is reported, not read as silence --------------------------------

def test_a_failed_analyzer_run_is_printed_and_unscored(monkeypatch, tmp_path, capsys):
    src = tmp_path / "x.mp3"
    src.write_bytes(b"x")

    def boom(indir, outdir, classifier):
        raise subprocess.CalledProcessError(1, ["analyze"], stderr="Traceback\nValueError: bad\n")
    monkeypatch.setattr(rs, "_analyze", boom)
    assert rs.score_targets([(src, "Genus species")], None) == {}
    err = capsys.readouterr().err
    assert "failed" in err and "ValueError: bad" in err


def test_audio_duration_is_none_when_ffprobe_is_absent(monkeypatch, tmp_path):
    monkeypatch.setattr(rs, "FFPROBE", str(tmp_path / "no-such-ffprobe"))
    assert rs.audio_duration(tmp_path / "x.wav") is None
