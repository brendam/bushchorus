"""Shared fixtures for the scripts test suite.

pyproject.toml's pytest `pythonpath` puts bushchorus/ and scripts/ on sys.path, so a test
imports a script module by its name.

Run from the bushchorus dir:  python -m pytest tests -q
"""
from __future__ import annotations

import time
from pathlib import Path

import pytest

BIRDNET = Path(__file__).resolve().parents[1]
SCRIPTS = BIRDNET / "scripts"


def require_script(name: str) -> Path:
    """Path of scripts/<name>.py, or skip the test when the file is absent.

    Export-ignored scripts are absent from a public clone."""
    path = SCRIPTS / (name + ".py")
    if not path.is_file():
        pytest.skip(f"{name}.py is local-only; the export does not carry it")
    return path


@pytest.fixture(autouse=True)
def no_real_sleep(monkeypatch):
    """Replace time.sleep with a recorder in every test and return the requested durations.

    The reference fetchers pace Xeno-canto requests with time.sleep. A test that needs
    elapsed time sets file times with os.utime."""
    calls: list[float] = []

    def _record(seconds: float = 0.0, *args, **kwargs) -> None:
        calls.append(seconds)

    monkeypatch.setattr(time, "sleep", _record)
    return calls
