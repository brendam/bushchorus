"""One card per clip: a window two detectors flagged is one card, the other detector's
detections its own lines, in Random and All."""
from __future__ import annotations

import re

import pytest
from fastapi.testclient import TestClient

from webapp import db, order, reviews, settings
from webapp.app import _collapse_pairs
from webapp.tests._helpers import LOC_1

from .conftest import make_store

config = settings.config

MAGPIE = "Gymnorhina tibicen"
PAGE = "/species/Australian%20Magpie?cls=bird&scope=all"

# Perch 0-5 s overlaps the birds windows at 0 and 3 s; the birds window at 30 s stands alone.
_ROWS = {
    "birds": [("f1.WAV", 0.0, 3.0, 0.88), ("f1.WAV", 3.0, 6.0, 0.70),
              ("f1.WAV", 30.0, 33.0, 0.60)],
    "perch": [("f1.WAV", 0.0, 5.0, 0.999)],
    "frogs": [],
}


def _cut(pattern: str, html: str) -> str:
    m = re.search(pattern, html, re.S)
    assert m, pattern
    return m.group(0)


@pytest.fixture
def stores(tmp_path, monkeypatch, review_dir, neutral_deployments):
    paths = {}
    for prof, rows in _ROWS.items():
        p = tmp_path / f"{prof}.sqlite"
        make_store(p, [{"deployment_id": LOC_1, "file": f, "start_s": s, "end_s": e,
                        "scientific_name": MAGPIE, "common_name": "Australian Magpie",
                        "confidence": c} for (f, s, e, c) in rows])
        paths[prof] = p
    monkeypatch.setattr(config, "db_path",
                        lambda profile: paths.get(profile, tmp_path / f"no-{profile}.sqlite"))
    cls_csv = tmp_path / "species_class.csv"
    cls_csv.write_text(f"scientific_name,class\n{MAGPIE},bird\n")
    monkeypatch.setattr(config, "species_class_path", lambda: cls_csv)
    db._species_class.cache_clear()
    order._class_frame_cached.cache_clear()
    reviews.init_db()
    yield paths
    db._species_class.cache_clear()
    order._class_frame_cached.cache_clear()


@pytest.fixture
def client(stores):
    from webapp.app import app
    with TestClient(app) as c:
        yield c


def _cand(det, start, end):
    return {"detector": det, "deployment_id": LOC_1, "file": "f1.WAV",
            "start_s": start, "end_s": end}


B0, B3, B30, P0 = _cand("birds", 0.0, 3.0), _cand("birds", 3.0, 6.0), \
    _cand("birds", 30.0, 33.0), _cand("perch", 0.0, 5.0)


def _cards(html):
    return re.findall(r'<article class="clip" data-profile="([^"]+)".*?data-start="([^"]+)"',
                      html, re.S)


def _own_lines(html, card_start):
    """The (profile, start, contained) of each own line on the card at *card_start*."""
    art = _cut(rf'<article class="clip"[^>]*data-start="{card_start}".*?</article>', html)
    return re.findall(r'class="corow crossgrid own (\w+)"\s+data-profile="([^"]+)"'
                      r'.*?data-start="([^"]+)"', art, re.S)


def _save(client, det, start, end, conf, verdict, **over):
    body = dict(profile=det, deployment_id=LOC_1, file="f1.WAV", start_s=start, end_s=end,
                scientific_name=MAGPIE, common_name="Australian Magpie", confidence=conf,
                verdict=verdict, clip_mode="all", row_kind="primary")
    body.update(over)
    r = client.post("/api/verdict", json=body)
    assert r.status_code == 200, r.text
    return r.json()


# --- The collapse rule ------------------------------------------------------------

def test_the_longer_window_is_the_card_whichever_comes_first(stores):
    assert _collapse_pairs([B0, P0]) == [P0]
    assert _collapse_pairs([P0, B0]) == [P0]
    assert _collapse_pairs([B0, P0, B3, B30]) == [P0, B30]


def test_a_page_judges_lines_against_its_own_cards_only(stores):
    # B30 fills the page before P0 is reached, so B0 stays a card.
    assert _collapse_pairs([B0, B30, P0], 2) == [B0, B30]
    # P0 arrives within the page and takes B0's place.
    assert _collapse_pairs([B0, P0, B30], 2) == [P0, B30]
    # A page of one is full at its first card.
    assert _collapse_pairs([B3, P0, B30], 1) == [B3]


# --- The page --------------------------------------------------------------------

def test_all_mode_serves_one_card_with_the_other_detectors_lines(client):
    html = client.get(f"{PAGE}&mode=all&n=20").text
    assert _cards(html) == [("perch", "0.0"), ("birds", "30.0")]
    assert "(2 clip(s))" in html
    # Both birds windows lie inside the played audio (0-5 s plus CLIP_PAD_S each side).
    assert _own_lines(html, "0.0") == [("contained", "birds", "0.0"),
                                       ("contained", "birds", "3.0")]
    assert _own_lines(html, "30.0") == []
    assert 'disabled title="Reject is locked' not in html
    # The header carries no badge; the clip's own verdict line does.
    head = _cut(r'<div class="clip-main">.*?</div>', html)
    assert "mbadge" not in head
    assert re.search(r'<div class="verdicts" role="group">\s*<span class="line-name">[^<]*</span>'
                     r'\s*<span class="line-model"><span class="mbadge m-perch"', html)
    # Every element that is one detection carries the same review key.
    assert html.count(f'data-rkey="birds|{LOC_1}|f1.WAV|0|{MAGPIE}"') == 1
    assert html.count(f'data-rkey="perch|{LOC_1}|f1.WAV|0|{MAGPIE}"') == 1


def test_the_clips_own_line_names_the_species_once(client):
    html = client.get(f"{PAGE}&mode=all&n=20").text
    assert len(re.findall(r'<div class="verdicts" role="group">\s*'
                          r'<span class="line-name">Australian Magpie</span>\s*'
                          r'<span class="line-model">', html)) == 2
    assert html.count('class="line-name"') == 2


def test_link_and_history_end_the_species_last_line(client):
    html = client.get(f"{PAGE}&mode=all&n=20").text
    tools = ('class="copy-link"', 'class="note-mark"', 'class="hist-toggle"')
    two = _cut(r'<article class="clip"[^>]*data-start="0.0".*?<div class="correction">', html)
    first, *own = two.split('class="corow crossgrid own')
    assert len(own) == 2
    assert not any(t in first or t in own[0] for t in tools)
    assert all(own[1].count(t) == 1 for t in tools)
    one = _cut(r'<article class="clip"[^>]*data-start="30.0".*?<div class="correction">', html)
    main = _cut(r'<div class="verdicts" role="group">.*?</div>', one)
    assert all(main.count(t) == 1 for t in tools)


def test_random_mode_serves_the_same_card(client):
    html = client.get(f"{PAGE}&mode=random&n=20").text
    assert sorted(_cards(html)) == [("birds", "30.0"), ("perch", "0.0")]
    assert len(_own_lines(html, "0.0")) == 2


def test_each_card_reserves_its_rail_after_the_host(client):
    """Each card has a spec-rail after its spec-host, with has-cross on the card with own lines."""
    html = client.get(f"{PAGE}&mode=all&n=20").text

    def rail_class(card_start):
        art = _cut(rf'<article class="clip"[^>]*data-start="{card_start}".*?</article>', html)
        m = re.search(r'<div class="spec-host"[^>]*></div>\s*<div class="(spec-rail[^"]*)"',
                      art)
        assert m, f"no rail after the host on the {card_start} card"
        return m.group(1).split()

    assert rail_class("0.0") == ["spec-rail", "has-cross"]
    assert rail_class("30.0") == ["spec-rail"]


def test_the_by_hour_legend_is_served_with_the_page(client):
    html = client.get(PAGE).text
    fig = re.search(r'<figure>(?:(?!</figure>).)*data-chart="activity_by_hour".*?</figure>',
                    html, re.S)
    assert fig and 'class="chart-legend bright-legend"' in fig.group(0)


def test_a_verdict_on_a_line_is_its_own_detectors_review(client):
    _save(client, "birds", 0.0, 3.0, 0.88, "accept", row_kind="crossgrid")
    key = ("birds", LOC_1, "f1.WAV", 0, MAGPIE)
    assert reviews.reviews_for_keys([key])[key]["verdict"] == "accept"
    assert reviews.reviews_for_keys([("perch",) + key[1:]])[("perch",) + key[1:]]["verdict"] \
        == "not-reviewed"
    # The card is still unverified, so it is served, with the line's verdict pressed.
    html = client.get(f"{PAGE}&mode=all&status=not-reviewed&n=20").text
    assert _cards(html) == [("perch", "0.0"), ("birds", "30.0")]
    line = _cut(r'class="corow crossgrid own contained".*?</div>\s*</div>', html)
    assert 'class="verdict v-accept on"' in line


def test_a_line_left_blank_comes_back_as_its_own_card(client):
    _save(client, "perch", 0.0, 5.0, 0.999, "accept")
    _save(client, "birds", 0.0, 3.0, 0.88, "accept", row_kind="crossgrid")
    # The unverified pool holds B3 and B30 only, so B3 is a card, with P0 as a verified
    # line whose window runs past the clip.
    html = client.get(f"{PAGE}&mode=all&status=not-reviewed&n=20").text
    assert _cards(html) == [("birds", "3.0"), ("birds", "30.0")]
    assert _own_lines(html, "3.0") == [("uncontained", "perch", "0.0")]
    line = _cut(r'class="corow crossgrid own uncontained".*?</div>\s*</div>', html)
    assert 'class="verdict v-accept on"' in line
    html = client.get(f"{PAGE}&mode=random&n=20").text
    assert sorted(_cards(html)) == [("birds", "3.0"), ("birds", "30.0")]
    # Unfiltered, P0 is in the pool and B3 is its line again.
    html = client.get(f"{PAGE}&mode=all&n=20").text
    assert _cards(html) == [("perch", "0.0"), ("birds", "30.0")]


def test_a_clip_link_to_the_line_opens_its_card(client):
    html = client.get(f"{PAGE}&mode=all&clip=f1.WAV@0.0").text
    assert _cards(html) == [("perch", "0.0")]
    assert len(_own_lines(html, "0.0")) == 2


# --- Two detectors on one grid ----------------------------------------------------

@pytest.fixture
def both_birdnets(stores, tmp_path):
    """A birdnet3 store sharing the birds windows at 0 and 30 s, with its own at 60 s."""
    stores["birdnet3"] = tmp_path / "birdnet3.sqlite"
    make_store(stores["birdnet3"], [
        {"deployment_id": LOC_1, "file": "f1.WAV", "start_s": s, "end_s": s + 3.0,
         "scientific_name": MAGPIE, "common_name": "Australian Magpie", "confidence": 0.8}
        for s in (0.0, 30.0, 60.0)])


def test_one_window_by_two_detectors_of_a_grid_is_one_card(both_birdnets, client):
    for mode in ("all", "random"):
        html = client.get(f"{PAGE}&mode={mode}&n=20").text
        assert sorted(_cards(html)) == [("birdnet3", "60.0"), ("birds", "30.0"),
                                        ("perch", "0.0")]
        card = _cut(r'<article class="clip"[^>]*data-start="30.0".*?</article>', html)
        assert re.findall(r'class="(corow own \w+)"\s+data-profile="([^"]+)"', card) == \
            [("corow own contained", "birdnet3")]
        assert 'class="spec-rail"' in card
        assert "other species in this window" not in card
        # The Perch card has a line for each detection in a 3 s window it overlaps.
        assert {(p, s) for _, p, s in _own_lines(html, "0.0")} == \
            {("birds", "0.0"), ("birds", "3.0"), ("birdnet3", "0.0")}


def test_each_birdnet_line_keeps_its_own_review(both_birdnets, client):
    _save(client, "birds", 30.0, 33.0, 0.60, "accept")
    # The BirdNET 3.0 detection is still unverified, so it is the card and birds its line.
    html = client.get(f"{PAGE}&mode=random&n=20").text
    assert ("birdnet3", "30.0") in _cards(html)
    card = _cut(r'<article class="clip"[^>]*data-start="30.0".*?</article>', html)
    line = _cut(r'class="corow own contained"\s+data-profile="birds".*?</div>\s*</div>', card)
    assert 'class="verdict v-accept on"' in line


def test_a_detectors_own_mode_keeps_its_card(both_birdnets, client):
    html = client.get(f"{PAGE}&mode=random:birdnet3&n=20").text
    assert {p for p, _ in _cards(html)} == {"birdnet3"}
    card = _cut(r'<article class="clip"[^>]*data-start="30.0".*?</article>', html)
    assert 'class="corow own contained"\n           data-profile="birds"' in card
