"""Tests for xc_repertoire_survey: a failed request is reported, not cached as empty."""
from __future__ import annotations

import json

import pytest

import xc_repertoire_survey as mod


@pytest.fixture(autouse=True)
def _no_pause(monkeypatch):
    monkeypatch.setattr(mod, "REQUEST_GAP_S", 0)
    monkeypatch.setattr(mod.config, "XC_COUNTRY", "australia")


def test_a_failed_request_is_an_error_payload_and_is_not_cached(tmp_path, monkeypatch, capsys):
    def boom(url, **kw):
        raise OSError("xeno-canto unreachable")
    monkeypatch.setattr(mod.netfetch, "get_json", boom)
    cache = tmp_path / "Genus_species.json"
    payload = mod.fetch_raw("Genus species", "key", cache, refresh=False)
    assert payload is not None
    assert payload["error"].startswith("OSError") and payload["recordings"] == []
    assert not cache.exists() and not list(tmp_path.glob("*.part"))
    row = mod.summarise("Genus species", payload)
    assert row["sufficient"] == "error" and row["n_recordings"] == 0
    assert "unreachable" in capsys.readouterr().out


def test_a_country_page_failure_does_not_fall_through_to_global(tmp_path, monkeypatch):
    calls = []

    def one_scope_only(url, **kw):
        calls.append(url)
        raise OSError("down")
    monkeypatch.setattr(mod.netfetch, "get_json", one_scope_only)
    mod.fetch_raw("Genus species", "key", tmp_path / "c.json", refresh=False)
    assert len(calls) == 1


def test_a_successful_fetch_is_cached_and_read_back(tmp_path, monkeypatch):
    page = {"numRecordings": "2", "numPages": 1,
            "recordings": [{"type": "song"}, {"type": "call"}]}
    monkeypatch.setattr(mod.netfetch, "get_json", lambda url, **kw: page)
    cache = tmp_path / "c.json"
    first = mod.fetch_raw("Genus species", "key", cache, refresh=False)
    assert json.loads(cache.read_text())["recordings"] == page["recordings"]
    monkeypatch.setattr(mod.netfetch, "get_json",
                        lambda url, **kw: pytest.fail("cache was not used"))
    assert mod.fetch_raw("Genus species", "key", cache, refresh=False) == first
    assert first is not None
    assert mod.summarise("Genus species", first)["error"] == ""
