"""Tests for the ALA status lookup in step10_conservation_status."""
from __future__ import annotations

import step10_conservation_status as c


def _fake_get_json(common):
    def get_json(url, retries=3):
        if "search.json" in url:
            return {"searchResults": {"results": [
                {"guid": "urn:lsid:x", "commonNameSingle": common}]}}
        return {"conservationStatuses": {"VIC": {"status": "vulnerable"}}}
    return get_json


def test_ala_status_returns_common_name(monkeypatch):
    monkeypatch.setattr(c, "get_json", _fake_get_json("Koala"))
    monkeypatch.setattr(c.config, "ALA_REGION", "VIC")
    st = c.ala_status("Phascolarctos cinereus")
    assert st["common"] == "Koala"
    assert st["region_status"] == "vulnerable"


def test_ala_status_reads_no_regional_list_without_a_region(monkeypatch):
    monkeypatch.setattr(c, "get_json", _fake_get_json("Koala"))
    monkeypatch.setattr(c.config, "ALA_REGION", "")
    assert c.ala_status("Phascolarctos cinereus")["region_status"] == ""
