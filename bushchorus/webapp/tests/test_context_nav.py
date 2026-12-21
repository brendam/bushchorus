"""Tests for the context-stepping controls on each clip.

The stepping runs in spectrogram.js, so these tests check the markup it reads.
"""
from __future__ import annotations


def test_every_clip_row_carries_context_controls(client):
    r = client.get("/species/Buff-rumped%20Thornbill?cls=bird&scope=all&mode=all&n=10")
    assert r.status_code == 200
    n_clips = r.text.count('<article class="clip"')
    assert n_clips > 0
    assert r.text.count('class="ctx-nav"') == n_clips
    for cls in ("ctx-prev", "ctx-next", "ctx-back", "ctx-status", "ctx-where"):
        assert cls in r.text
    # The previous and next buttons show only ‹ and ›. The aria-label is their accessible name.
    assert r.text.count('aria-label="Previous audio window"') == n_clips
    assert r.text.count('aria-label="Next audio window"') == n_clips


def test_reference_panel_has_no_context_controls(client):
    # A reference recording has no surrounding audio to step into.
    r = client.get("/species/Buff-rumped%20Thornbill?cls=bird&scope=all")
    head = r.text.split('<article class="clip"')[0]
    assert "ctx-nav" not in head


def test_context_status_sits_above_the_player_not_in_the_header_row(client):
    r = client.get("/species/Buff-rumped%20Thornbill?cls=bird&scope=all&mode=all&n=10")
    card = r.text.split('<article class="clip"')[1]
    header, rest = card.split('<div class="ctx-anchor">', 1)
    assert "ctx-status" not in header
    assert rest.index('class="ctx-status"') < rest.index('class="spec-host"')


# --- Step length --------------------------------------------------------------
# The step is the profile's grid length, since a file's final window can be shorter.

def test_window_s_comes_from_the_grid_not_the_clip():
    from webapp import settings
    assert settings.window_s("birds") == 3.0
    assert settings.window_s("frogs") == 3.0
    assert settings.window_s("perch") == 5.0
    assert settings.window_s("no-such-profile") is None


def test_clip_article_stamps_nominal_window_length(client):
    # spectrogram.js steps by data-winlen, settings.window_s() for the clip's profile.
    r = client.get("/species/Buff-rumped%20Thornbill?cls=bird&scope=all&mode=top:birds&n=10")
    assert r.status_code == 200
    n_clips = r.text.count('<article class="clip"')
    assert n_clips > 0
    # The template writes data-winlen only when the profile has a grid.
    assert r.text.count('data-winlen="') == n_clips
    assert 'data-winlen="3.0"' in r.text
