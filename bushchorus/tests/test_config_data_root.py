"""Tests for the BUSHCHORUS_DATA_ROOT setting."""
from __future__ import annotations

import importlib.util
from pathlib import Path

import config


def _load(monkeypatch, value):
    """A separate copy of config, executed with BUSHCHORUS_DATA_ROOT set to *value* or unset.
    The config module the rest of the suite imported keeps its import-time values."""
    if value is None:
        monkeypatch.delenv("BUSHCHORUS_DATA_ROOT", raising=False)
    else:
        monkeypatch.setenv("BUSHCHORUS_DATA_ROOT", str(value))
    spec = importlib.util.spec_from_file_location("config_copy", config.__file__)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_data_defaults_to_the_workspace_data_tree_when_env_unset(monkeypatch):
    cfg = _load(monkeypatch, None)
    assert cfg.DATA == cfg.WORKSPACE / "data"
    assert isinstance(cfg.DATA, Path)


def test_env_overrides_data(monkeypatch, tmp_path):
    cfg = _load(monkeypatch, tmp_path / "recordings")
    assert cfg.DATA == tmp_path / "recordings"
    assert isinstance(cfg.DATA, Path)


def test_deployment_audio_dir_follows_the_override(monkeypatch, tmp_path):
    """deployment_audio_dir() resolves under the override root."""
    root = tmp_path / "recordings"
    cfg = _load(monkeypatch, root)
    dep = {"path": "site-a/loc-1"}
    assert cfg.deployment_audio_dir(dep) == root / "site-a" / "loc-1"


def test_override_expands_user(monkeypatch):
    cfg = _load(monkeypatch, "~/some-mirror")
    assert cfg.DATA == Path.home() / "some-mirror"


def test_empty_env_value_is_ignored(monkeypatch):
    """An empty BUSHCHORUS_DATA_ROOT leaves DATA at its default. Path("") would be the
    current directory."""
    cfg = _load(monkeypatch, "")
    assert cfg.DATA == cfg.WORKSPACE / "data"

