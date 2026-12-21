"""Tests that run_perch_batch.sh reads its default deployments from config.DEPLOYMENTS."""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

BIRDNET = Path(__file__).resolve().parents[1]

import config  # noqa: E402

SCRIPT = BIRDNET / "scripts" / "run_perch_batch.sh"


def _default_ids() -> list[str]:
    """The deployment ids run_perch_batch.sh launches with no arguments, from running its
    `$PY -c` command."""
    src = SCRIPT.read_text()
    m = re.search(r"\$PY -c '(.+?)'\)", src, re.S)
    assert m, "run_perch_batch.sh no longer lists deployments with a python -c"
    out = subprocess.run([sys.executable, "-c", m.group(1)],
                         cwd=BIRDNET, capture_output=True, text=True, check=True)
    return out.stdout.split()


def test_script_has_no_hardcoded_deployment_list():
    # Comment lines may name an id. The extra id is one config.DEPLOYMENTS does not hold.
    code = [ln for ln in SCRIPT.read_text().splitlines()
            if ln.strip() and not ln.lstrip().startswith("#")]
    for dep_id in [d["id"] for d in config.DEPLOYMENTS] + ["site-z/loc-9"]:
        assert not any(dep_id in ln for ln in code), dep_id


def test_every_default_deployment_id_resolves():
    for dep_id in _default_ids():
        config.get_deployment(dep_id)          # raises KeyError if unknown


def test_defaults_are_the_audiomoth_deployments():
    expected = [d["id"] for d in config.DEPLOYMENTS
                if not d["skip"] and d["source"] != "ad-hoc"]
    assert _default_ids() == expected


def test_an_empty_default_list_exits_before_launching(tmp_path):
    out = subprocess.run(["bash", str(SCRIPT)], env={"PYTHON": "true", "PATH": "/usr/bin:/bin"},
                         cwd=tmp_path, capture_output=True, text=True)
    assert out.returncode == 1
    assert "no deployment to run" in out.stderr
    assert "launched" not in out.stdout
