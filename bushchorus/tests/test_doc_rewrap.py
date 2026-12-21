"""tools/doc-rewrap.py keeps an image whole: its alt text is not rendered text, so the line
is never split inside it and never counts as long. The tool is export-ignored, so the public
copy skips this file."""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

TOOL = Path(__file__).resolve().parents[2] / "tools" / "doc-rewrap.py"
if not TOOL.exists():
    pytest.skip("tools/doc-rewrap.py is not in this copy", allow_module_level=True)
spec = importlib.util.spec_from_file_location("doc_rewrap", TOOL)
assert spec is not None and spec.loader is not None
rewrap = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rewrap)

IMAGE = ("![The detectors turn recordings into detections; the detections feed the reports "
         "and the review app, whose verdicts give each detector's precision.]"
         "(images/how-the-parts-fit.svg)")


def test_an_image_is_one_token_of_no_width():
    assert rewrap.tokens(IMAGE) == [IMAGE]
    assert rewrap.rendered(IMAGE) == 0


def test_an_image_line_is_left_alone():
    src = "Intro.\n\n" + IMAGE + "\n\nAfter.\n"
    assert rewrap.rewrap(src) == (src, [])
