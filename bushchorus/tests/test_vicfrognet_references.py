"""Tests for step07_vicfrognet_reference_clips: the label split and a staged install."""
from __future__ import annotations

import csv
from pathlib import Path

import pytest

import audio_validate
import step07_vicfrognet_reference_clips as mod


def test_label_splits_on_the_first_underscore_both_ways():
    assert mod.split_label("Litoria ewingii or verreauxii_Southern Brown Tree Frog") == \
        ("Litoria ewingii or verreauxii", "Southern Brown Tree Frog")
    assert mod.split_label("Crinia signifera_Common Eastern_Froglet") == \
        ("Crinia signifera", "Common Eastern_Froglet")
    assert mod.split_label("Noise") == ("", "Noise")


def _ok(path, **kwargs):
    return audio_validate.CheckResult(
        clip_id=str(kwargs.get("clip_id", "")), source=str(kwargs.get("source", "")),
        scientific_name=str(kwargs.get("scientific_name", "")),
        profile=str(kwargs.get("profile", "")), path=Path(path),
        original_name=Path(path).name, verdict="ok", accepted=True)


def _refuse(path, **kwargs):
    r = _ok(path, **kwargs)
    r.verdict, r.accepted, r.note = audio_validate.SILENT, False, "silent"
    return r


def _training(tmp_path, n=2):
    src = tmp_path / "train"
    src.mkdir()
    return [(src / f"c{i}.wav").with_suffix(".wav") for i in range(n)]


def test_install_writes_the_clips_their_credits_and_the_sidecar(tmp_path, monkeypatch):
    clips = _training(tmp_path)
    for c in clips:
        c.write_bytes(b"RIFF")
    monkeypatch.setattr(mod.audio_validate, "validate_saved_audio", _ok)
    folder = tmp_path / "clips" / "Crinia_signifera"
    checks: list = []
    row = mod.install_species("Crinia signifera", "Common Eastern Froglet", clips, folder,
                              check_log=tmp_path / "log.csv", quarantine=tmp_path / "q",
                              checks=checks)
    assert row is not None
    assert row["n_clips"] == "2" and row["file"] == "_REFERENCE_Crinia_signifera_VicFrogNET_1.wav"
    assert len(mod.reference_audio(folder)) == 2
    with (folder / "_REFERENCE_credits.csv").open(newline="") as fh:
        credits = list(csv.DictReader(fh))
    assert [c["file"] for c in credits] == [p.name for p in mod.reference_audio(folder)]
    assert all(c["license"] == "CC-BY-4.0" and c["record"] == mod.ZENODO for c in credits)
    assert (folder / "_REFERENCE_source.txt").exists()
    assert len(checks) == 2


def test_every_clip_refused_keeps_the_folders_old_references(tmp_path, monkeypatch):
    clips = _training(tmp_path)
    for c in clips:
        c.write_bytes(b"RIFF")
    monkeypatch.setattr(mod.audio_validate, "validate_saved_audio", _refuse)
    folder = tmp_path / "clips" / "Crinia_signifera"
    folder.mkdir(parents=True)
    old = folder / "_REFERENCE_Crinia_signifera_XC1_1.mp3"
    old.write_bytes(b"old")
    (folder / "_REFERENCE_credits.csv").write_text("file\n")
    row = mod.install_species("Crinia signifera", "Common Eastern Froglet", clips, folder,
                              check_log=tmp_path / "log.csv", quarantine=tmp_path / "q",
                              checks=[])
    assert row is None
    assert old.read_bytes() == b"old" and (folder / "_REFERENCE_credits.csv").exists()
    assert not list(folder.glob("*VicFrogNET*"))


def test_no_frog_store_is_a_clean_exit_that_names_all_species(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(mod.config, "db_path", lambda profile: tmp_path / "absent.sqlite")
    with pytest.raises(SystemExit) as e:
        mod.target_species(all_species=False)
    assert e.value.code == 0
    out = capsys.readouterr().out
    assert "found no frogs" in out and "--all-species" in out
