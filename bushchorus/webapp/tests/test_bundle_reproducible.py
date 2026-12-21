"""Tests for the deploy bundle: its bytes depend only on the content of the shipped files."""
from __future__ import annotations

import hashlib
import subprocess
import tarfile
import time
from pathlib import Path

import pytest

import config
from webapp.tests._helpers import load_module_at

BIRDNET_DIR = Path(config.__file__).resolve().parent
DEPLOY = BIRDNET_DIR / "webapp" / "deploy"


def _load_make_bundle():
    """The make_bundle module, loaded from webapp/deploy/."""
    return load_module_at(DEPLOY / "make_bundle.py", "make_bundle")


@pytest.fixture(scope="module")
def mb():
    return _load_make_bundle()


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def test_two_builds_are_byte_identical(mb, tmp_path, monkeypatch):
    """Builds at different wall-clock times give the same bytes."""
    a, b = tmp_path / "a.tar.gz", tmp_path / "b.tar.gz"

    monkeypatch.setattr(time, "time", lambda: 1_000_000_000.0)
    mb.build_tarball(a)
    monkeypatch.setattr(time, "time", lambda: 2_000_000_000.0)
    mb.build_tarball(b)

    assert _sha(a) == _sha(b)


def test_every_member_is_normalised(mb, tmp_path):
    """Owner, names, mode and mtime are fixed on every member, the generated
    webapp/_version.txt included."""
    dest = tmp_path / "build.tar.gz"
    mb.build_tarball(dest)
    when = mb.source_date_epoch()

    seen = set()
    with tarfile.open(dest, "r:gz") as tar:
        members = tar.getmembers()
        for m in members:
            seen.add(m.name)
            assert m.uid == 0 and m.gid == 0, m.name
            assert m.uname == "" and m.gname == "", m.name
            assert m.mtime == when, m.name
            expected = 0o755 if m.isdir() else 0o644
            assert m.mode == expected, f"{m.name}: {oct(m.mode)}"
    assert "webapp/_version.txt" in seen
    assert len(members) > 1


def test_gzip_header_carries_no_clock_or_filename(mb, tmp_path):
    """RFC 1952: bytes 4-7 are MTIME, and bit 3 of the FLG byte is FNAME."""
    dest = tmp_path / "build.tar.gz"
    mb.build_tarball(dest)
    head = dest.read_bytes()[:10]

    assert head[:2] == b"\x1f\x8b"
    assert head[4:8] == b"\x00\x00\x00\x00"
    assert not head[3] & 0x08


def test_source_date_prefers_the_environment(mb, monkeypatch):
    monkeypatch.setenv("SOURCE_DATE_EPOCH", "1234567890")
    assert mb.source_date_epoch() == 1234567890


def test_source_date_falls_back_to_the_head_commit(mb, monkeypatch):
    monkeypatch.delenv("SOURCE_DATE_EPOCH", raising=False)
    git = subprocess.run(
        ["git", "log", "-1", "--format=%ct"],
        cwd=BIRDNET_DIR, capture_output=True, text=True, timeout=3,
    )
    if git.returncode != 0:
        pytest.skip("not a git checkout")
    assert mb.source_date_epoch() == int(git.stdout.strip())


def test_content_changes_the_bytes_but_the_clock_does_not(mb, tmp_path, monkeypatch):
    """Editing a shipped file changes the archive, and a rebuild alone does not. The tree
    is a copy outside git."""
    root = tmp_path / "tree"
    for rel in ["webapp/Dockerfile", "webapp/static/app.js", *mb.CONTEXT_FILES]:
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_bytes((BIRDNET_DIR / rel).read_bytes())
    monkeypatch.setattr(mb, "BIRDNET_DIR", root)
    monkeypatch.setattr(mb, "WEBAPP_DIR", root / "webapp")
    monkeypatch.setenv("SOURCE_DATE_EPOCH", "1234567890")
    monkeypatch.setattr(time, "time", lambda: 1_000_000_000.0)

    before, same, after = (tmp_path / n for n in ("before.tar.gz", "same.tar.gz", "after.tar.gz"))
    mb.build_tarball(before)
    mb.build_tarball(same)
    with open(root / "webapp" / "static" / "app.js", "ab") as f:
        f.write(b"\n// reproducibility probe\n")
    mb.build_tarball(after)

    assert _sha(before) == _sha(same)
    assert _sha(before) != _sha(after)
