"""Tests for perch_infer over 0-byte and undecodable WAVs, and for load_model()'s import order."""
from __future__ import annotations

from pathlib import Path

import pandas as pd

import perch_infer as pi


class _FakeModel:
    """Stand-in for the Perch model. A file not starting with `RIFF` raises IndexError, as
    opensoundscape's SafeDataset does when no sample in a batch loads."""

    classes = ["Cacatua galerita"]

    def __init__(self):
        self.seen: list[str] = []
        self.options: dict = {}

    def predict(self, paths, **kw):
        self.options = kw
        self.seen.extend(Path(p).name for p in paths)
        for p in paths:
            if not Path(p).read_bytes().startswith(b"RIFF"):
                raise IndexError("None of the samples in the SafeDataset loaded.")
        idx = pd.MultiIndex.from_tuples([(paths[0], 0.0, 5.0)], names=["file", "start", "end"])
        return pd.DataFrame({"Cacatua galerita": [0.9]}, index=idx)


def _wire(tmp_path, monkeypatch):
    """Point run_deployment() at directories under *tmp_path* and the _FakeModel."""
    audio = tmp_path / "audio"
    audio.mkdir()
    out = tmp_path / "out"
    monkeypatch.setattr(pi.config, "deployment_audio_dir", lambda dep: audio)
    monkeypatch.setattr(pi.config, "raw_out_dir", lambda dep, profile: out)
    monkeypatch.setattr(pi, "scientific_to_common", lambda: {})
    model = _FakeModel()
    monkeypatch.setattr(pi, "load_model", lambda: model)
    return audio, out, model


def _csv(out, stem):
    return out / f"{stem}.Perch.results.csv"


def test_zero_byte_wav_does_not_abort_run(tmp_path, monkeypatch):
    """A 0-byte WAV is skipped and the files either side of it still get a result CSV."""
    audio, out, model = _wire(tmp_path, monkeypatch)
    (audio / "20240101_000000.WAV").write_bytes(b"RIFF....valid")
    (audio / "20240101_001000.WAV").write_bytes(b"")
    (audio / "20240101_002000.WAV").write_bytes(b"RIFF....valid")

    rc = pi.run_deployment({"id": "test/dep"}, min_conf=0.5)

    assert rc == 0
    assert model.seen == ["20240101_000000.WAV", "20240101_002000.WAV"]
    assert _csv(out, "20240101_000000").exists()
    assert _csv(out, "20240101_002000").exists()
    assert not _csv(out, "20240101_001000").exists()


def test_unreadable_nonempty_wav_is_skipped_not_fatal(tmp_path, monkeypatch):
    """A non-empty WAV that predict() cannot decode is skipped, and the run returns 0."""
    audio, out, _model = _wire(tmp_path, monkeypatch)
    (audio / "20240101_000000.WAV").write_bytes(b"RIFF....valid")
    (audio / "20240101_001000.WAV").write_bytes(b"not a real wav at all")  # reaches predict()
    (audio / "20240101_002000.WAV").write_bytes(b"RIFF....valid")

    rc = pi.run_deployment({"id": "test/dep"}, min_conf=0.5)

    assert rc == 0
    assert _csv(out, "20240101_000000").exists()
    assert _csv(out, "20240101_002000").exists()
    assert not _csv(out, "20240101_001000").exists()


def test_valid_files_all_processed_when_nothing_is_corrupt(tmp_path, monkeypatch):
    """With no bad WAVs, every file gets a result CSV."""
    audio, out, _model = _wire(tmp_path, monkeypatch)
    for stem in ("20240101_000000", "20240101_001000", "20240101_002000"):
        (audio / f"{stem}.WAV").write_bytes(b"RIFF....valid")

    rc = pi.run_deployment({"id": "test/dep"}, min_conf=0.5)

    assert rc == 0
    for stem in ("20240101_000000", "20240101_001000", "20240101_002000"):
        assert _csv(out, stem).exists()


def test_a_recording_s_leftover_end_is_dropped_whatever_the_package_default(tmp_path,
                                                                           monkeypatch):
    audio, _out, model = _wire(tmp_path, monkeypatch)
    (audio / "20240101_000000.WAV").write_bytes(b"RIFF....valid")
    pi.run_deployment({"id": "test/dep"}, min_conf=0.5)
    assert "final_clip" in model.options and model.options["final_clip"] is None


def test_load_model_imports_tensorflow_before_the_model_zoo(monkeypatch, tmp_path):
    import builtins
    import types

    order = []
    fakes = {
        "tensorflow": types.SimpleNamespace(config=types.SimpleNamespace(
            optimizer=types.SimpleNamespace(set_jit=lambda on: None))),
        "bioacoustics_model_zoo": types.SimpleNamespace(Perch2=lambda: types.SimpleNamespace()),
        "torch": types.SimpleNamespace(device=lambda name: name),
    }
    real_import = builtins.__import__

    def recording_import(name, *args, **kwargs):
        if name in fakes:
            order.append(name)
            return fakes[name]
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", recording_import)
    monkeypatch.setenv("TFHUB_CACHE_DIR", str(tmp_path))

    pi.load_model.__wrapped__()

    assert order.index("tensorflow") < order.index("bioacoustics_model_zoo")
