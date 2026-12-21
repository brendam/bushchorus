"""Build version string, from git describe and the last commit date.

deploy/make_bundle.py writes it to _version.txt in the deploy bundle. app_version()
reads that file before asking git.
"""
from __future__ import annotations

import subprocess
from functools import lru_cache
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_VERSION_FILE = _HERE / "_version.txt"


def git_version(cwd: Path = _HERE, paths: list[str] | None = None) -> str | None:
    """Version string from git describe and the last commit date of the repository at
    `cwd`. `paths` limits only the dirty check."""
    try:
        described = subprocess.run(
            ["git", "describe", "--tags", "--always"],
            cwd=cwd, capture_output=True, text=True, timeout=3, check=True,
        ).stdout.strip()
        date = subprocess.run(
            ["git", "log", "-1", "--format=%cs"],
            cwd=cwd, capture_output=True, text=True, timeout=3, check=True,
        ).stdout.strip()
        if not described or not date:
            return None
        rev = f"{described} {date}"
        status_cmd = ["git", "status", "--porcelain"]
        if paths:
            status_cmd += ["--", *paths]
        dirty = subprocess.run(
            status_cmd,
            cwd=cwd, capture_output=True, text=True, timeout=3, check=True,
        ).stdout.strip()
        return f"{rev} (dirty)" if dirty else rev
    except (OSError, subprocess.SubprocessError):
        return None


@lru_cache(maxsize=1)
def app_version() -> str:
    if _VERSION_FILE.exists():
        baked = _VERSION_FILE.read_text(encoding="utf-8").strip()
        if baked:
            return baked
    return git_version() or "unknown"
