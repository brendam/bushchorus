"""git_version() against a throwaway repository."""
from __future__ import annotations

import subprocess
import zipfile
from pathlib import Path

import pytest

from webapp import version
from webapp.version import archive_version, git_version


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
        cwd=cwd, capture_output=True, text=True, check=True,
    ).stdout.strip()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    _git(tmp_path, "init", "-q", "-b", "main")
    (tmp_path / "a.txt").write_text("one\n")
    _git(tmp_path, "add", "a.txt")
    _git(tmp_path, "commit", "-q", "-m", "one")
    return tmp_path


def _head(repo: Path) -> tuple[str, str]:
    return tuple(_git(repo, "log", "-1", "--format=%h %cs").split())  # type: ignore[return-value]


def test_untagged_is_short_sha_and_date(repo):
    sha, date = _head(repo)
    assert git_version(cwd=repo) == f"{sha} {date}"


def test_tagged_commit_is_the_tag_and_date(repo):
    _git(repo, "tag", "v0.1.0")
    _, date = _head(repo)
    assert git_version(cwd=repo) == f"v0.1.0 {date}"


def test_commit_after_tag_carries_tag_distance_and_sha(repo):
    _git(repo, "tag", "v0.1.0")
    (repo / "a.txt").write_text("two\n")
    _git(repo, "commit", "-q", "-am", "two")
    sha, date = _head(repo)
    assert git_version(cwd=repo) == f"v0.1.0-1-g{sha} {date}"


def test_uncommitted_change_marks_dirty(repo):
    (repo / "a.txt").write_text("edited\n")
    assert (git_version(cwd=repo) or "").endswith(" (dirty)")


def test_paths_limit_the_dirty_check(repo):
    (repo / "b.txt").write_text("untracked\n")
    assert "(dirty)" in (git_version(cwd=repo) or "")
    assert "(dirty)" not in (git_version(cwd=repo, paths=["a.txt"]) or "(dirty)")


def test_not_a_repository_is_none(tmp_path):
    assert git_version(cwd=tmp_path) is None


@pytest.mark.parametrize("text, expected", [
    ("v0.2.0-3-gabc1234 2026-12-24\n", "v0.2.0-3-gabc1234 2026-12-24"),
    ("$Format:%(describe:tags) %cs$\n", None),
    ("%(describe:tags) 2026-12-24\n", None),
    (None, None),
])
def test_archive_version(tmp_path, monkeypatch, text, expected):
    path = tmp_path / "archive_version.txt"
    if text is not None:
        path.write_text(text)
    monkeypatch.setattr(version, "_ARCHIVE_FILE", path)
    assert archive_version() == expected


def test_git_fills_in_the_committed_archive_file(repo):
    """The committed text goes through a real git archive with the attribute GitHub reads."""
    name = "archive_version.txt"
    (repo / name).write_text((Path(version.__file__).parent / name).read_text())
    (repo / ".gitattributes").write_text(f"{name} export-subst\n")
    _git(repo, "add", name, ".gitattributes")
    _git(repo, "commit", "-q", "-m", "two")
    _git(repo, "tag", "v0.1.0")
    _, date = _head(repo)
    _git(repo, "archive", "-o", "a.zip", "HEAD", name)
    with zipfile.ZipFile(repo / "a.zip") as z:
        assert z.read(name).decode().strip() == f"v0.1.0 {date}"
