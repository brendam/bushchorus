"""Tests for step11_reconcile_reviews' backups directory, read from BUSHCHORUS_NAS_DEPLOY."""
from __future__ import annotations

import step11_reconcile_reviews as step11


def test_backup_dir_unset_is_none(monkeypatch):
    monkeypatch.delenv("BUSHCHORUS_NAS_DEPLOY", raising=False)
    assert step11.default_backup_dir() is None


def test_backup_dir_is_deploy_plus_backups(monkeypatch, tmp_path):
    monkeypatch.setenv("BUSHCHORUS_NAS_DEPLOY", str(tmp_path))
    assert step11.default_backup_dir() == tmp_path / "backups"


def test_newest_snapshot_of_none_is_none():
    assert step11.newest_snapshot(None) is None
