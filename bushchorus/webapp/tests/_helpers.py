"""Helpers shared by the webapp tests.

The clip keys are TypedDicts, so pyright checks each splatted field against the
reviews.py signatures.
"""
from __future__ import annotations

import html
import importlib.util
import json
import re
from pathlib import Path
from types import ModuleType
from typing import TypedDict

from webapp import reviews

# Neutral deployment ids that the neutral_deployments fixture (bushchorus/conftest.py) registers.
LOC_1 = "site-a/loc-1"
LOC_2 = "site-a/loc-2"
LOC_3 = "site-a/loc-3"
ADHOC = "site-b/loc-1"

# Town-centre fallbacks: Bendigo and Ballarat.
NEUTRAL_TOWN_COORDS = {"site-a": (-36.76, 144.28), "site-b": (-37.56, 143.85)}


class ClipKey(TypedDict):
    """The clip identity every reviews.py lookup/write is keyed on."""

    profile: str
    deployment_id: str
    file: str
    start_s: float
    scientific_name: str


class ClipWindow(TypedDict):
    """A detection's window in its file, with the detector's confidence."""

    deployment_id: str
    file: str
    start_s: float
    confidence: float


class WindowKey(TypedDict):
    """A ClipKey without the species: the key of one clip window."""

    profile: str
    deployment_id: str
    file: str
    start_s: float


def load_module_at(path: Path, name: str) -> ModuleType:
    """Import the file at *path* as a module named *name*, for the scripts in
    webapp/deploy/, which has no __init__.py."""
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None, f"no import spec for {path}"
    assert spec.loader is not None, f"import spec for {path} has no loader"
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def draw_stamp(page: str) -> dict:
    """Parse the data-draw JSON stamped on a clip row."""
    m = re.search(r'data-draw="([^"]*)"', page)
    assert m, "no data-draw stamp found"
    return json.loads(html.unescape(m.group(1)))


def verdict_of(**key) -> str:
    """One reviewer's verdict for a clip and species."""
    return reviews.get_review(**key)["verdict"]


class Unreadable(type(Path("/"))):
    """A path whose every probe raises EACCES, like another user's SMB mount."""

    def exists(self, *a, **k):
        raise PermissionError(13, "Permission denied")

    def is_dir(self, *a, **k):
        raise PermissionError(13, "Permission denied")

    def iterdir(self):
        raise PermissionError(13, "Permission denied")
