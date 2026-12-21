"""Test that reference_ranking.py imports no network, config or scoring module."""
from __future__ import annotations

from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


def test_reference_ranking_is_pure():
    src = (SCRIPTS / "reference_ranking.py").read_text()
    for forbidden in ("import netfetch", "import urllib", "import config", "reference_scoring"):
        assert forbidden not in src, f"reference_ranking should not {forbidden}"
