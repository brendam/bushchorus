"""settings.NAS_AUDIO_DIR: read from BUSHCHORUS_NAS_AUDIO, and isolated in every test."""
from __future__ import annotations

from webapp import settings

# Read at import time, i.e. before the autouse isolation fixture patches it.
_IMPORT_TIME_NAS_AUDIO_DIR = settings.NAS_AUDIO_DIR


def test_nas_audio_dir_is_none_when_unset(monkeypatch):
    monkeypatch.delenv("BUSHCHORUS_NAS_AUDIO", raising=False)
    assert settings.nas_audio_dir_from_env({}) is None


def test_nas_audio_dir_comes_from_the_env(tmp_path):
    env = {"BUSHCHORUS_NAS_AUDIO": str(tmp_path)}
    assert settings.nas_audio_dir_from_env(env) == tmp_path


def test_a_blank_value_is_unset():
    assert settings.nas_audio_dir_from_env({"BUSHCHORUS_NAS_AUDIO": "  "}) is None


def test_the_nas_dir_is_isolated_for_every_test():
    seen = settings.NAS_AUDIO_DIR
    assert not str(seen).startswith("/Volumes/"), seen
    assert seen != _IMPORT_TIME_NAS_AUDIO_DIR, "autouse isolation fixture not applied"


def test_probing_the_isolated_dir_is_safe():
    """The isolated NAS_AUDIO_DIR is a missing directory under the pytest temp root."""
    assert settings.NAS_AUDIO_DIR is not None
    assert settings.NAS_AUDIO_DIR.exists() is False
