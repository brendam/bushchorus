"""Tests of the review app when only some of the detectors have a store."""
from __future__ import annotations

import re
from typing import NamedTuple

import pytest
from fastapi.testclient import TestClient

from webapp import db, order, reviews, settings
from webapp.app import DETECTOR_LABELS
from webapp.tests._helpers import LOC_1

from .conftest import make_store

config = settings.config

MAGPIE = ("Gymnorhina tibicen", "Australian Magpie")
FROGLET = ("Crinia signifera", "Common Eastern Froglet")
SPECIES = {"bird": MAGPIE, "frog": FROGLET}

WINDOW_S = {"birds": 3.0, "birdnet3": 3.0, "frogs": 3.0, "perch": 5.0}
SUBSETS = [("birds",), ("birdnet3",), ("perch",), ("frogs",), ("birdnet3", "perch")]


class Install(NamedTuple):
    client: TestClient
    detectors: tuple[str, ...]


def _serving(cls: str, detectors: tuple[str, ...]) -> set[str]:
    return set(config.CLASS_DETECTORS[cls]) & set(detectors)


def _classes(detectors: tuple[str, ...]) -> list[str]:
    return [c for c in SPECIES if _serving(c, detectors)]


def _badges(html: str) -> set[str]:
    return set(re.findall(r'class="mbadge m-(\w+)', html))


def _cards(html: str) -> list[tuple[str, float]]:
    return [(d, float(s)) for d, s in re.findall(
        r'<article class="clip" data-profile="([^"]+)"[^>]*data-start="([^"]+)"', html)]


@pytest.fixture(params=SUBSETS, ids="+".join)
def install(request, tmp_path, monkeypatch, review_dir, neutral_deployments):
    """The app with a store for each detector in the subset and no file for the others."""
    detectors = request.param
    monkeypatch.setattr(config, "db_path", lambda profile: tmp_path / f"{profile}.sqlite")
    for i, det in enumerate(detectors):
        make_store(config.db_path(det), [
            {"file": "f1.WAV", "start_s": start, "end_s": start + WINDOW_S[det],
             "scientific_name": sci, "common_name": common, "confidence": 0.95}
            for cls, (sci, common) in SPECIES.items() if det in config.CLASS_DETECTORS[cls]
            for start in (60.0 * i, 60.0 * i + 30.0)])
    cls_csv = tmp_path / "species_class.csv"
    cls_csv.write_text("scientific_name,class\n" + "".join(
        f"{sci},{cls}\n" for cls, (sci, _) in SPECIES.items()))
    monkeypatch.setattr(config, "species_class_path", lambda: cls_csv)
    db._species_class.cache_clear()
    order._class_frame_cached.cache_clear()
    from webapp.app import app
    with TestClient(app) as c:
        yield Install(c, detectors)
    db._species_class.cache_clear()
    order._class_frame_cached.cache_clear()


def test_every_page_opens_for_every_class(install):
    for cls in settings.CLASSES:
        for path in ("/", "/about", "/how-to-review", "/deployments", "/api/charts/index",
                     "/api/precision.csv"):
            r = install.client.get(path, params={"cls": cls})
            assert r.status_code == 200, (cls, path)


def test_the_species_list_has_only_the_detectors_present(install):
    for cls in _classes(install.detectors):
        html = install.client.get("/", params={"cls": cls, "scope": "all"}).text
        assert SPECIES[cls][1] in html
        assert _badges(html) == _serving(cls, install.detectors)


def test_the_about_page_lists_only_the_detectors_present(install):
    html = install.client.get("/about").text
    listed = {d for d, label in DETECTOR_LABELS.items() if f"<b>{label}</b><sup>" in html}
    assert listed == set(install.detectors)


def test_the_charts_count_the_detections(install):
    for cls in _classes(install.detectors):
        for path in ("/api/charts/index", f"/api/charts/species/{SPECIES[cls][1]}"):
            r = install.client.get(path, params={"cls": cls, "scope": "all"})
            assert r.status_code == 200, (cls, path)
            assert sum(r.json()["activity_by_hour"]["values"]) > 0, (cls, path)


def test_each_clip_mode_serves_the_detectors_clips(install):
    for cls in _classes(install.detectors):
        dets = _serving(cls, install.detectors)
        page = f"/species/{SPECIES[cls][1]}?cls={cls}&scope=all&n=20"
        for mode in ("", "&mode=random", "&mode=all"):
            html = install.client.get(page + mode).text
            assert len(_cards(html)) == 2 * len(dets), (cls, mode)
            assert {d for d, _ in _cards(html)} == dets, (cls, mode)
        for det in dets:
            for mode in ("random", "top", "bottom"):
                html = install.client.get(f"{page}&mode={mode}:{det}").text
                assert [d for d, _ in _cards(html)] == [det, det], (cls, mode, det)


def test_a_saved_verdict_is_stored_and_filtered_on(install):
    for cls in _classes(install.detectors):
        sci, common = SPECIES[cls]
        page = f"/species/{common}?cls={cls}&scope=all&n=20&mode=all"
        for det, start in _cards(install.client.get(page).text):
            r = install.client.post("/api/verdict", json=dict(
                profile=det, deployment_id=LOC_1, file="f1.WAV", start_s=start,
                end_s=start + WINDOW_S[det], scientific_name=sci, common_name=common,
                confidence=0.95, verdict="accept", clip_mode="all", row_kind="primary"))
            assert r.status_code == 200, r.text
            key = (det, LOC_1, "f1.WAV", reviews.start_ms(start), sci)
            assert reviews.reviews_for_keys([key])[key]["verdict"] == "accept"
        n = 2 * len(_serving(cls, install.detectors))
        assert len(_cards(install.client.get(page + "&status=accept").text)) == n
        assert _cards(install.client.get(page + "&status=not-reviewed").text) == []
