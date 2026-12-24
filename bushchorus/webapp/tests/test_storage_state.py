"""storage.deployment_storage(): a deployment's local state and NAS mirror presence."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from webapp import settings, storage
from webapp.tests._helpers import Unreadable

config = settings.config
DEP = {"id": "t/d", "site": "t", "location": "d", "source": config.DEFAULT_SOURCE}


def _setup(monkeypatch, *, local_dir, stats=(0, 0, 0), nas_dir):
    """Point storage at *local_dir* and *nas_dir*, with _dir_stats() returning *stats*:
    (file count, logical bytes, on-disk bytes)."""
    monkeypatch.setattr(storage.config, "deployment_audio_dir", lambda dep: local_dir)
    monkeypatch.setattr(storage, "_dir_stats", lambda d: stats)
    monkeypatch.setattr(settings, "NAS_AUDIO_DIR", nas_dir)


def test_state_online_only_when_blocks_mostly_unallocated(tmp_path, monkeypatch):
    local = tmp_path / "local"
    local.mkdir()
    _setup(monkeypatch, local_dir=local, stats=(3, 1000, 50),  # 5% on disk
           nas_dir=tmp_path / "no-nas")
    assert storage.deployment_storage(DEP, {}, {})["state"] == "online-only"


def test_state_local_when_blocks_fully_allocated(tmp_path, monkeypatch):
    local = tmp_path / "local"
    local.mkdir()
    _setup(monkeypatch, local_dir=local, stats=(3, 1000, 960),  # 96% on disk
           nas_dir=tmp_path / "no-nas")
    assert storage.deployment_storage(DEP, {}, {})["state"] == "local"


def test_state_partial_in_between(tmp_path, monkeypatch):
    local = tmp_path / "local"
    local.mkdir()
    _setup(monkeypatch, local_dir=local, stats=(3, 1000, 500),  # 50% on disk
           nas_dir=tmp_path / "no-nas")
    assert storage.deployment_storage(DEP, {}, {})["state"] == "partial"


def test_state_on_nas_when_local_absent_but_mirrored(tmp_path, monkeypatch):
    nas = tmp_path / "nas"
    (nas / "t" / "d").mkdir(parents=True)               # DEP's mirror, <site>/<location>
    _setup(monkeypatch, local_dir=tmp_path / "gone", nas_dir=nas)
    row = storage.deployment_storage(DEP, {}, {})
    assert row["state"] == "on-nas" and row["on_nas"] is True


def test_nas_mirror_is_found_for_a_non_audiomoth_source(tmp_path, monkeypatch):
    nas = tmp_path / "nas"
    (nas / "t" / "d").mkdir(parents=True)
    dep = {**DEP, "source": "ad-hoc"}
    _setup(monkeypatch, local_dir=tmp_path / "gone", nas_dir=nas)
    row = storage.deployment_storage(dep, {}, {})
    assert row["on_nas"] is True
    assert row["state"] == "on-nas"


def test_state_missing_when_neither_local_nor_nas(tmp_path, monkeypatch):
    _setup(monkeypatch, local_dir=tmp_path / "gone", nas_dir=tmp_path / "no-nas")
    row = storage.deployment_storage(DEP, {}, {})
    assert row["state"] == "missing" and row["on_nas"] is False


def test_targets_and_reviewed_are_surfaced(tmp_path, monkeypatch):
    local = tmp_path / "local"
    local.mkdir()
    _setup(monkeypatch, local_dir=local, stats=(3, 1000, 960), nas_dir=tmp_path / "no-nas")
    row = storage.deployment_storage(DEP, {"t/d": 12}, {"t/d": 7})
    assert row["review_target"] == 12 and row["reviewed"] == 7


# --- Unreadable NAS root or local directory ---------------------------------

def test_unreadable_nas_does_not_raise(tmp_path, monkeypatch):
    _setup(monkeypatch, local_dir=tmp_path / "gone",
           nas_dir=Unreadable("/mnt/nas/audio"))
    storage.deployment_storage(DEP, {}, {})       # must not raise


def test_unreadable_nas_is_unknown_not_absent(tmp_path, monkeypatch):
    _setup(monkeypatch, local_dir=tmp_path / "gone",
           nas_dir=Unreadable("/mnt/nas/audio"))
    row = storage.deployment_storage(DEP, {}, {})
    assert row["nas_readable"] is False
    assert row["on_nas"] is None
    assert row["state"] == "nas-unknown"          # no local tree, so neither copy is confirmed


def test_unreadable_nas_still_reports_local_state(tmp_path, monkeypatch):
    local = tmp_path / "local"
    local.mkdir()
    _setup(monkeypatch, local_dir=local, stats=(3, 1000, 960),
           nas_dir=Unreadable("/mnt/nas/audio"))
    row = storage.deployment_storage(DEP, {}, {})
    assert row["state"] == "local"
    assert row["on_nas"] is None and row["nas_readable"] is False


def test_readable_nas_reports_readable_true(tmp_path, monkeypatch):
    nas = tmp_path / "nas"
    (nas / "t" / "d").mkdir(parents=True)
    _setup(monkeypatch, local_dir=tmp_path / "gone", nas_dir=nas)
    row = storage.deployment_storage(DEP, {}, {})
    assert row["nas_readable"] is True and row["on_nas"] is True


def test_unreadable_local_dir_does_not_raise(tmp_path, monkeypatch):
    _setup(monkeypatch, local_dir=Unreadable("/mnt/local"),
           nas_dir=tmp_path / "no-nas")
    row = storage.deployment_storage(DEP, {}, {})
    assert row["local_visible"] is False


def test_state_when_there_is_no_nas_root(tmp_path, monkeypatch):
    """NAS_AUDIO_DIR unset leaves on_nas None and the state read from the local tree."""
    local = tmp_path / "local"
    local.mkdir()
    _setup(monkeypatch, local_dir=local, stats=(3, 1000, 960), nas_dir=None)
    row = storage.deployment_storage(DEP, {}, {})
    assert row["on_nas"] is None
    assert row["state"] == "local"


def test_no_local_tree_and_no_nas_root_is_unknown(tmp_path, monkeypatch):
    _setup(monkeypatch, local_dir=tmp_path / "absent", nas_dir=None)
    assert storage.deployment_storage(DEP, {}, {})["state"] == "nas-unknown"


def test_a_profile_with_no_store_has_no_review_targets(tmp_path, monkeypatch):
    monkeypatch.setattr(storage.config, "db_path", lambda profile: tmp_path / "absent.sqlite")
    assert storage.deployment_targets("birds") == {}


def test_dir_stats_counts_the_file_size_where_there_is_no_block_count(tmp_path, monkeypatch):
    (tmp_path / "20240615_060000.WAV").write_bytes(b"x" * 1000)
    real = Path.stat

    def stat(self, **k):
        st = real(self, **k)
        return SimpleNamespace(st_mode=st.st_mode, st_size=st.st_size)
    monkeypatch.setattr(Path, "stat", stat)
    assert storage._dir_stats(tmp_path) == (1, 1000, 1000)
