"""Build version string, from git describe and the last commit date.

app_version() reads the deploy bundle's _version.txt, then the archive_version.txt of a
downloaded ZIP, then git.
"""
from __future__ import annotations

import subprocess
from functools import lru_cache
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_VERSION_FILE = _HERE / "_version.txt"
# Holds a `$Format:...$` placeholder, which `git archive` fills in when the file has the
# `export-subst` attribute.
_ARCHIVE_FILE = _HERE / "archive_version.txt"


def git_version(cwd: Path = _HERE, paths: list[str] | None = None) -> str | None:
    """Version string from git describe and the last commit date of the repository at
    `cwd`. `paths` limits only the dirty check."""
    try:
        described = subprocess.run(
            ["git", "describe", "--tags", "--always"],
            cwd=cwd, capture_output=True, text=True, encoding="utf-8", timeout=3, check=True,
        ).stdout.strip()
        date = subprocess.run(
            ["git", "log", "-1", "--format=%cs"],
            cwd=cwd, capture_output=True, text=True, encoding="utf-8", timeout=3, check=True,
        ).stdout.strip()
        if not described or not date:
            return None
        rev = f"{described} {date}"
        status_cmd = ["git", "status", "--porcelain"]
        if paths:
            status_cmd += ["--", *paths]
        dirty = subprocess.run(
            status_cmd,
            cwd=cwd, capture_output=True, text=True, encoding="utf-8", timeout=3, check=True,
        ).stdout.strip()
        return f"{rev} (dirty)" if dirty else rev
    except (OSError, subprocess.SubprocessError):
        return None


def archive_version() -> str | None:
    """The version `git archive` wrote into a downloaded ZIP, or None if it is unfilled.

    `git archive` can replace `$Format` and still leave `%(describe)` as text."""
    if not _ARCHIVE_FILE.exists():
        return None
    text = _ARCHIVE_FILE.read_text(encoding="utf-8").strip()
    return None if not text or "$Format" in text or "%(" in text else text


@lru_cache(maxsize=1)
def app_version() -> str:
    if _VERSION_FILE.exists():
        baked = _VERSION_FILE.read_text(encoding="utf-8").strip()
        if baked:
            return baked
    return archive_version() or git_version() or "unknown"
