"""Tests of the WAVs step02_run_birdnet.py sends to the analyser, and the command it builds."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

import config
import step02_run_birdnet as step02

DEP = {"id": "made-up-site/made-up-spot", "site": "made-up-site", "location": "made-up-spot",
       "path": "made-up-site/made-up-spot", "lat": None, "lon": None, "skip": False}


@pytest.fixture
def site(tmp_path, monkeypatch):
    """An audio folder, a raw results root and the stub analyser's calls, each (command, WAV
    names). The stub writes a results CSV for each WAV linked in the batch folder."""
    audio = tmp_path / "audio"
    audio.mkdir()
    monkeypatch.setattr(config, "deployment_audio_dir", lambda dep: audio)
    monkeypatch.setattr(config, "raw_out_dir", lambda dep, profile: tmp_path / "raw" / profile)
    monkeypatch.setattr(step02.location, "resolve_location", lambda dep, folder: None)
    calls: list[tuple[list[str], list[str]]] = []

    def fake_call(cmd):
        indir, out = Path(cmd[3]), Path(cmd[cmd.index("-o") + 1])
        links = sorted(indir.iterdir())
        assert all(p.read_bytes() == (audio / p.name).read_bytes() for p in links)
        for p in links:
            (out / f"{p.stem}.BirdNET.results.csv").write_text("Start (s)\n")
        calls.append((cmd, [p.name for p in links]))
        return 0

    monkeypatch.setattr(step02.subprocess, "call", fake_call)
    return audio, tmp_path / "raw", calls


def _wavs(audio: Path, *names: str) -> None:
    for n in names:
        (audio / n).write_bytes(b"")


def _results(out: Path, *stems: str, tag: str = "BirdNET") -> None:
    out.mkdir(parents=True, exist_ok=True)
    for s in stems:
        (out / f"{s}.{tag}.results.csv").write_text("Start (s)\n")


def test_each_unanalysed_wav_is_analysed_once_in_batches(site, monkeypatch):
    audio, raw, calls = site
    _wavs(audio, "20240101_000000.WAV", "20240101_010000.wav", "20240101_020000.WAV",
          "20240101_030000.WAV", "20240101_040000.WAV", "notes.txt", "._20240101_000000.WAV")
    _results(raw / "birds", "20240101_020000")
    monkeypatch.setattr(step02, "BATCH_SIZE", 2)
    assert step02.run_deployment(DEP, "birds", 0.5, 4) == 0
    assert [len(b) for _cmd, b in calls] == [2, 2]
    assert sorted(n for _cmd, b in calls for n in b) == [
        "20240101_000000.WAV", "20240101_010000.wav", "20240101_030000.WAV",
        "20240101_040000.WAV"]
    assert len(list((raw / "birds").glob("*.results.csv"))) == 5
    cmd = calls[0][0]
    assert cmd[cmd.index("--birdnet") + 1] == "2.4"
    assert cmd[cmd.index("--n_workers") + 1] == "4" and "--split_tables" in cmd
    assert "-t" not in cmd and "--skip_existing_results" not in cmd
    assert not Path(cmd[3]).exists()

    calls.clear()
    assert step02.run_deployment(DEP, "birds", 0.5, 4) == 0
    assert calls == []


@pytest.mark.parametrize("hard_links", [True, False])
def test_wavs_reach_the_analyser_where_symbolic_links_are_refused(site, monkeypatch, hard_links):
    audio, raw, calls = site
    (audio / "20240101_000000.WAV").write_bytes(b"sound")

    def refuse(*a, **k):
        raise OSError(1314, "A required privilege is not held by the client")
    monkeypatch.setattr(Path, "symlink_to", refuse)
    if not hard_links:
        monkeypatch.setattr(Path, "hardlink_to", refuse)
    assert step02.run_deployment(DEP, "birds", 0.5, 4) == 0
    assert [b for _cmd, b in calls] == [["20240101_000000.WAV"]]
    assert (audio / "20240101_000000.WAV").read_bytes() == b"sound"


def test_copied_batches_close_at_the_byte_limit_and_linked_ones_do_not(site, monkeypatch):
    audio, raw, calls = site
    names = [f"20240101_0{h}0000.WAV" for h in range(5)]
    for n in names:
        (audio / n).write_bytes(b"x" * 100)
    monkeypatch.setattr(step02, "COPY_LIMIT", 200)
    assert step02.run_deployment(DEP, "birds", 0.5, 4) == 0
    assert [len(b) for _cmd, b in calls] == [5]

    def refuse(*a, **k):
        raise OSError(1314, "A required privilege is not held by the client")
    monkeypatch.setattr(Path, "symlink_to", refuse)
    monkeypatch.setattr(Path, "hardlink_to", refuse)
    calls.clear()
    assert step02.run_deployment(DEP, "birdnet3", 0.5, 4) == 0
    assert [len(b) for _cmd, b in calls] == [2, 2, 1]
    assert [n for _cmd, b in calls for n in b] == names


def test_files_of_keeps_only_the_wavs_the_other_profile_analysed(site):
    audio, raw, calls = site
    _wavs(audio, "20240101_000000.WAV", "20240101_010000.WAV", "20240101_020000.WAV",
          "20240101_030000.WAV")
    _results(raw / "perch", "20240101_000000", "20240101_010000", "20240101_020000",
             tag="Perch")
    _results(raw / "birdnet3", "20240101_000000")
    assert step02.run_deployment(DEP, "birdnet3", 0.1, 4, files_of="perch") == 0
    assert [b for _cmd, b in calls] == [["20240101_010000.WAV", "20240101_020000.WAV"]]
    cmd = calls[0][0]
    assert cmd[cmd.index("--birdnet") + 1] == "3.0"


def test_a_failed_batch_stops_the_deployment_and_keeps_earlier_results(site, monkeypatch):
    audio, raw, calls = site
    _wavs(audio, "20240101_000000.WAV", "20240101_010000.WAV", "20240101_020000.WAV")
    monkeypatch.setattr(step02, "BATCH_SIZE", 1)
    real = step02.subprocess.call
    monkeypatch.setattr(step02.subprocess, "call",
                        lambda cmd: real(cmd) if not calls else 3)
    assert step02.run_deployment(DEP, "birds", 0.5, 4) == 3
    assert len(calls) == 1
    assert len(list((raw / "birds").glob("*.results.csv"))) == 1


def test_a_custom_classifier_is_named_and_no_birdnet_model_is_chosen(tmp_path):
    prof = {"classifier": tmp_path / "Frog.tflite", "use_geo": False}
    cmd = step02.analyze_command(tmp_path / "in", tmp_path / "out", prof, 0.5, 8, [])
    assert cmd[cmd.index("--classifier") + 1] == str(tmp_path / "Frog.tflite")
    assert "--birdnet" not in cmd


def test_files_of_is_refused_for_perch(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["step02_run_birdnet.py", "--all", "--profile", "perch",
                                      "--files-of", "birds"])
    with pytest.raises(SystemExit) as e:
        step02.main()
    assert "--files-of" in str(e.value.code) and "perch" in str(e.value.code)
