"""Tests for the Xeno-canto API client."""
from __future__ import annotations

import importlib

import xc_api


def test_the_api_endpoint_is_defined_once():
    """The survey takes XENO_CANTO_API from xc_api."""
    assert xc_api.XENO_CANTO_API == "https://xeno-canto.org/api/3/recordings"
    survey = importlib.import_module("xc_repertoire_survey")
    assert survey.XENO_CANTO_API is xc_api.XENO_CANTO_API


def test_survey_raw_dir_is_xc_raw_under_the_profile_reports_dir(monkeypatch, tmp_path):
    monkeypatch.setattr(xc_api.config, "reports_dir", lambda profile: tmp_path / profile)
    assert xc_api.survey_raw_dir("birds") == tmp_path / "birds" / "xc-raw"
