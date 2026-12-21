"""Tests for the one-clip address (`clip=<file>@<start>`) on the species page and its copy link."""
from __future__ import annotations

import re

from webapp.tests._helpers import LOC_1, LOC_2, draw_stamp

THORNBILL = "Buff-rumped%20Thornbill"
THORNBILL_SCI = "Acanthiza reguloides"
PAGE = f"/species/{THORNBILL}?cls=bird&scope=all"

# A clip <article>'s data-profile, data-file, data-start and id, in their species.html order.
ARTICLE = re.compile(r'<article class="clip" data-profile="([^"]+)"[^>]*'
                     r'data-file="([^"]+)"[^>]*data-start="([^"]+)"[^>]*id="([^"]+)"')


def _clips(html) -> list[tuple[str, str]]:
    return [(file, start) for _prof, file, start, _id in ARTICLE.findall(html)]


def _ids(html) -> list[str]:
    return [m[3] for m in ARTICLE.findall(html)]


def test_clip_param_pins_the_page_to_one_clip(client):
    # f3.WAV has Thornbill windows at 5.0 and 20.0, so the start picks one.
    html = client.get(f"{PAGE}&mode=all&clip=f3.WAV@5.0").text
    assert _clips(html) and set(_clips(html)) == {("f3.WAV", "5.0")}
    # One card for the window: the perch detection, with the birds one as its own line.
    assert _ids(html) == ["clip-perch-f3.WAV@5.0"]
    assert 'class="corow crossgrid own contained"' in html
    assert 'data-profile="birds"' in html
    stamp = draw_stamp(html)
    assert stamp["clip"] == "f3.WAV@5.0" and stamp["pool_n"] == len(_clips(html))
    assert "f3.WAV @5.0s" in html      # the help line names the clip


def test_clip_param_wins_over_any_mode(client):
    for mode in ("random", "top:birds", ""):
        html = client.get(f"{PAGE}&mode={mode}&clip=f3.WAV@5.0").text
        assert _clips(html) and set(_clips(html)) == {("f3.WAV", "5.0")}, mode


def test_dep_param_disambiguates_a_recurring_file_name(client):
    got = _clips(client.get(f"{PAGE}&clip=f3.WAV@5.0&dep={LOC_2}").text)
    assert got and set(got) == {("f3.WAV", "5.0")}
    html = client.get(f"{PAGE}&clip=f3.WAV@5.0&dep={LOC_1}").text
    assert _clips(html) == []
    assert f"No clip f3.WAV @5.0s in {LOC_1}" in html


def test_unmatched_or_malformed_clip_is_the_empty_state_not_a_404(client):
    r = client.get(f"{PAGE}&clip=nope.WAV@1.0")
    assert r.status_code == 200 and _clips(r.text) == []
    assert "No clip nope.WAV @1.0s" in r.text
    for bad in ("garbage", "f3.WAV@", "@5.0", "f3.WAV@five"):
        r = client.get(f"{PAGE}&clip={bad}")
        assert r.status_code == 200 and _clips(r.text) == [], bad
        assert "No clip" in r.text, bad


def test_every_clip_carries_its_own_link(client):
    html = client.get(f"{PAGE}&mode=all&n=20").text
    hrefs = re.findall(r'<a class="copy-link" href="([^"]+)"', html)
    assert len(hrefs) == len(_clips(html)) >= 4
    assert len(set(_ids(html))) == len(_ids(html))
    for (file, start), href in zip(_clips(html), hrefs, strict=True):
        assert href.startswith(f"/species/{THORNBILL}?cls=bird&scope=all&mode=all&clip=")
        assert f"clip={file}%40{start}" in href and "&dep=site-a" in href
    html2 = client.get(hrefs[0]).text
    assert _clips(html2) and set(_clips(html2)) == {_clips(html)[0]}


# --- BUSHCHORUS_PUBLIC_URL: the base of the copied link ---------------------------
# Unset, the link stays relative and copies whatever address the page was opened on.

def test_public_url_from_env_normalises_and_validates():
    from webapp import settings
    assert settings.public_url_from_env({}) == ""
    assert settings.public_url_from_env({"BUSHCHORUS_PUBLIC_URL": "  "}) == ""
    assert settings.public_url_from_env(
        {"BUSHCHORUS_PUBLIC_URL": "https://listen.example.au/"}) == "https://listen.example.au"
    assert settings.public_url_from_env(
        {"BUSHCHORUS_PUBLIC_URL": " http://nas.local:8000 "}) == "http://nas.local:8000"
    import pytest
    with pytest.raises(ValueError):
        settings.public_url_from_env({"BUSHCHORUS_PUBLIC_URL": "listen.example.au"})
    with pytest.raises(ValueError):
        settings.public_url_from_env({"BUSHCHORUS_PUBLIC_URL": "https://listen.example.au/app"})


def test_copy_link_is_built_on_the_public_url_when_set(client, monkeypatch):
    from webapp import settings
    monkeypatch.setattr(settings, "PUBLIC_URL", "https://listen.example.au")
    html = client.get(f"{PAGE}&mode=all&n=5").text
    hrefs = re.findall(r'<a class="copy-link" href="([^"]+)"', html)
    assert hrefs
    for href in hrefs:
        assert href.startswith(f"https://listen.example.au/species/{THORNBILL}?cls=bird&scope=all&mode=all&clip=")
    # Every other link on the page stays relative.
    assert 'href="https://listen.example.au/species/' not in html.replace(
        'class="copy-link" href="https://listen.example.au/species/', "")


def test_copy_link_stays_relative_when_public_url_unset(client, monkeypatch):
    from webapp import settings
    monkeypatch.setattr(settings, "PUBLIC_URL", "")
    html = client.get(f"{PAGE}&mode=all&n=5").text
    hrefs = re.findall(r'<a class="copy-link" href="([^"]+)"', html)
    assert hrefs and all(h.startswith("/species/") for h in hrefs)
