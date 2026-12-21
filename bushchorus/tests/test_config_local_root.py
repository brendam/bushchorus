"""Tests for the BUSHCHORUS_LOCAL_DIR setting: every path of this installation's own
material hangs off config.LOCAL, and the default keeps today's layout."""
from __future__ import annotations

import importlib.util
from pathlib import Path

import config


def _load(monkeypatch, value):
    """A separate copy of config, executed with BUSHCHORUS_LOCAL_DIR set to *value* or unset.
    The config module the rest of the suite imported keeps its import-time values."""
    if value is None:
        monkeypatch.delenv("BUSHCHORUS_LOCAL_DIR", raising=False)
    else:
        monkeypatch.setenv("BUSHCHORUS_LOCAL_DIR", str(value))
    spec = importlib.util.spec_from_file_location("config_copy", config.__file__)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# What a fresh checkout's config resolves each local path to, relative to LOCAL.
LOCAL_PATHS = {
    "RESULTS": "results",
    "CLIPS": "clips",
    "REPORTS": "reports",
    "PERCH_TABLES": "models/perch",
    "PROFILES_DIR": "profiles",
    "LOCAL_REGISTRY": "deployments.local.toml",
    "PRIVATE_STRINGS": "private-strings.local.txt",
}


def test_local_defaults_to_the_local_folder_beside_the_code_when_env_unset(monkeypatch):
    cfg = _load(monkeypatch, None)
    assert cfg.LOCAL == cfg.ROOT / "local"
    for name, rel in LOCAL_PATHS.items():
        assert getattr(cfg, name) == cfg.ROOT / "local" / rel, name


def test_env_moves_every_local_path_together(monkeypatch, tmp_path):
    cfg = _load(monkeypatch, tmp_path / "site")
    assert cfg.LOCAL == tmp_path / "site"
    for name, rel in LOCAL_PATHS.items():
        assert getattr(cfg, name) == tmp_path / "site" / rel, name
    assert isinstance(cfg.LOCAL, Path)


def test_the_shipped_files_stay_beside_the_code(monkeypatch, tmp_path):
    cfg = _load(monkeypatch, tmp_path / "site")
    assert cfg.MODELS == cfg.ROOT / "models"
    assert cfg.EXAMPLE_REGISTRY == cfg.ROOT / "deployments.example.toml"
    assert cfg.DATA == cfg.WORKSPACE / "data"


def test_the_site_built_tables_and_allowlist_are_under_the_root(monkeypatch, tmp_path):
    cfg = _load(monkeypatch, tmp_path / "site")
    tables = tmp_path / "site" / "models" / "perch"
    assert cfg.species_class_path() == tables / "species_class.csv"
    assert cfg.species_common_path() == tables / "species_common.csv"
    assert cfg.reference_rejects_path() == tables / "reference_rejects.csv"
    assert cfg.advisories_path() == tables / "advisories.csv"
    assert cfg.PROFILES["perch"]["allowlist"] == tables / "allowlist.txt"
    # The curated tables the builds read stay with the code.
    assert cfg.synonyms_path() == cfg.ROOT / "models" / "perch" / "synonyms.csv"
    assert cfg.species_common_overrides_path().parent == cfg.ROOT / "models" / "perch"


def test_profile_path_prefers_the_root_and_falls_back_to_the_shipped_example(monkeypatch,
                                                                             tmp_path):
    cfg = _load(monkeypatch, tmp_path / "site")
    # Nothing under the root: the shipped path, which exists only for the example site.
    assert cfg.profile_path("example-site") == cfg.ROOT / "profiles" / "example-site.toml"
    assert cfg.profile_path("example-site").exists()
    assert cfg.profile_path("site-a") == cfg.ROOT / "profiles" / "site-a.toml"
    # A profile under the root wins.
    (tmp_path / "site" / "profiles").mkdir(parents=True)
    (tmp_path / "site" / "profiles" / "site-a.toml").write_text(
        '[exclude]\nspecies = ["Larus dominicanus"]\n')
    assert cfg.profile_path("site-a") == tmp_path / "site" / "profiles" / "site-a.toml"
    assert cfg.site_exclusions("site-a") == {"Larus dominicanus"}
    assert cfg.site_exclusions("site-b") == set()


def test_importing_config_creates_the_output_folders_under_the_root(monkeypatch, tmp_path):
    _load(monkeypatch, tmp_path / "site")
    for rel in ("results", "clips", "reports", "models/perch"):
        assert (tmp_path / "site" / rel).is_dir(), rel
