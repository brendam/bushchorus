"""Tests for the review-status filters and paging on the index and species pages."""
from __future__ import annotations

import re

import pytest
from fastapi.testclient import TestClient

from webapp import settings
from webapp.tests._helpers import LOC_1

from .conftest import make_store

config = settings.config
# the client fixture builds its own store, so these tests need no real store

_SCI = "Acanthiza reguloides"
_COMMON = "Buff-rumped Thornbill"
# six clips, three pages at n=2: with four, page 2 would clamp back and hide a skip
_N_CLIPS = 6


@pytest.fixture
def client(review_dir, tmp_path, monkeypatch, neutral_deployments):
    path = tmp_path / "detections.sqlite"
    make_store(path, [
        {"deployment_id": LOC_1, "file": f"f{i}.WAV",
         "detection_datetime": f"2024-09-12T{10 + i:02d}:00:00+10:00", "hour": 10 + i,
         "start_s": float(i), "end_s": float(i) + 3.0,
         "scientific_name": _SCI, "common_name": _COMMON, "confidence": 0.9 - i * 0.05}
        for i in range(_N_CLIPS)])
    monkeypatch.setattr(settings.config, "db_path", lambda profile: path)
    # db_path serves this one store to every profile, so a second detector would double
    # the pool
    monkeypatch.setattr(settings, "class_detectors", lambda cls: ["birds"])
    from webapp import db
    monkeypatch.setattr(settings.config, "species_class_path",
                        lambda: tmp_path / "no_species_class.csv")
    db._species_class.cache_clear()
    from webapp.app import app
    with TestClient(app) as c:
        yield c
    db._species_class.cache_clear()


def _clips_on_page(html: str) -> list[tuple[str, str, str, str]]:
    """Profile, deployment, file and start of each clip <article> on a page.
    Co-species rows carry the same data-* attributes, so only the article tag is read."""
    def attr(tag, name):
        m = re.search(r'data-%s="([^"]*)"' % name, tag)
        return m.group(1) if m else ""
    return [(attr(t, "profile"), attr(t, "deployment"), attr(t, "file"), attr(t, "start"))
            for t in re.findall(r'<article class="clip"[^>]*>', html)]


def _review(client, file, start, verdict, remarks=None):
    return client.post("/api/verdict", json=dict(
        profile="birds", deployment_id=LOC_1, file=file, start_s=start,
        end_s=start + 3, scientific_name=_SCI, common_name=_COMMON,
        confidence=0.5, verdict=verdict, remarks=remarks))


def test_index_verdict_counts_are_links_to_filtered_view(client):
    _review(client, "f0.WAV", 0.0, "accept")
    html = client.get("/?cls=bird&scope=all&sort=frequency").text
    # the accept count links to the species page filtered to status=accept
    assert re.search(r'href="/species/[^"]*mode=all[^"]*status=accept"[^>]*>\s*1\s*<', html)


def test_index_count_links_use_the_default_page_size(client, monkeypatch):
    monkeypatch.setattr(settings, "DEFAULT_CLIP_N", 7)
    _review(client, "f0.WAV", 0.0, "accept")
    html = client.get("/?cls=bird&scope=all&sort=frequency").text
    assert re.search(r'href="/species/[^"]*[&;]n=7&[^"]*status=accept"', html)


def test_status_filter_shows_only_that_verdict(client):
    _review(client, "f0.WAV", 0.0, "accept")
    _review(client, "f1.WAV", 1.0, "reject")
    _review(client, "f2.WAV", 2.0, "reject")
    base = f"/species/{_COMMON.replace(' ', '%20')}?cls=bird&scope=all&mode=all&n=20"
    page = _clips_on_page(client.get(f"{base}&status=reject").text)
    starts = sorted(s for _, _, _, s in page)
    assert starts == ["1.0", "2.0"]
    page = _clips_on_page(client.get(f"{base}&status=accept").text)
    assert [s for _, _, _, s in page] == ["0.0"]


def test_comment_search_filters_by_remarks(client):
    _review(client, "f0.WAV", 0.0, "reject", remarks="chainsaw firewood?")
    _review(client, "f1.WAV", 1.0, "reject", remarks="just wind")
    base = f"/species/{_COMMON.replace(' ', '%20')}?cls=bird&scope=all&mode=all&n=20"
    page = _clips_on_page(client.get(f"{base}&q=firewood").text)
    assert [s for _, _, _, s in page] == ["0.0"]  # q matches part of a remark


def test_unreviewed_pagination_does_not_skip_when_reviewing(client):
    n = 2
    url = (f"/species/{_COMMON.replace(' ', '%20')}"
           f"?cls=bird&scope=all&mode=all&n={n}&status=not-reviewed")
    seen = []
    for _ in range(20):  # a bound on the walk if paging fails to end
        r = client.get(url)
        assert r.status_code == 200
        page = _clips_on_page(r.text)
        if not page:
            break
        seen.extend(page)
        # accepting each shown clip shrinks the not-reviewed pool under the page boundary
        for prof, dep, f, start in page:
            assert client.post("/api/verdict", json=dict(
                profile=prof, deployment_id=dep, file=f, start_s=float(start),
                end_s=float(start) + 3, scientific_name=_SCI,
                common_name=_COMMON, confidence=0.5, verdict="accept")).status_code == 200
        m = re.search(r'<a href="([^"]+)">next', r.text)
        if not m:
            break
        url = m.group(1).replace("&amp;", "&")
    assert len(seen) == _N_CLIPS, f"saw {len(seen)} of {_N_CLIPS} (skipped some)"
    assert len(set(seen)) == _N_CLIPS, "a clip was shown more than once"


def test_status_vocabulary_is_the_canonical_set(client):
    """Any other `status=` value, `unreviewed` included, and the `unreviewed=` parameter
    apply no filter."""
    from webapp.app import _normalise_status
    assert _normalise_status("not-reviewed") == "not-reviewed"
    assert _normalise_status("reject") == "reject"
    assert _normalise_status("flagged") == "flagged"
    assert _normalise_status("") == "" and _normalise_status("all") == ""
    assert _normalise_status("unreviewed") == ""
    base = (f"/species/{_COMMON.replace(' ', '%20')}"
            f"?cls=bird&scope=all&mode=all&n=20")
    _review(client, "f0.WAV", 0.0, "accept")
    assert len(_clips_on_page(client.get(f"{base}&status=unreviewed").text)) == _N_CLIPS
    assert len(_clips_on_page(client.get(f"{base}&unreviewed=1").text)) == _N_CLIPS
