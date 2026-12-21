"""The index page's thresholds panel and the badge tooltips take their floors from
config.PROFILES, so a changed floor setting shows in the app."""
from __future__ import annotations

from webapp import app

PROFILES = {
    "birds": {"min_conf": 0.6, "store_min_conf": None},
    "frogs": {"min_conf": 0.6, "store_min_conf": None},
    "perch": {"min_conf": 0.95, "store_min_conf": 0.995},
}


def test_threshold_text_follows_the_profiles():
    text = app.detector_thresholds(PROFILES)
    assert text["birds"]["floor"] == "keeps windows scoring ≥ 0.60"
    assert text["frogs"]["shown"] == "shown as a 60–100% confidence"
    assert text["perch"]["floor"] == "presence only — keeps windows ≥ 0.995"


def test_tooltips_follow_the_profiles():
    tips = app.detector_tooltips(PROFILES)
    assert tips["birds"].endswith("score 0.6–1.0")
    assert tips["frogs"].endswith("score 0.6–1.0")
