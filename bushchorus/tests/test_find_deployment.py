"""Tests for config.find_deployment."""
from __future__ import annotations

import logging

import pytest

import config
from webapp.tests._helpers import LOC_1


def test_a_registered_id_resolves(neutral_deployments):
    dep = config.find_deployment(LOC_1)
    assert dep is not None and dep["id"] == LOC_1


@pytest.mark.unknown_deployment
def test_an_unknown_id_is_none_and_warns_once(caplog):
    caplog.set_level(logging.WARNING, logger="config")
    assert config.find_deployment("nope/never-1") is None
    assert config.find_deployment("nope/never-1") is None
    assert config.find_deployment("nope/never-2") is None
    warned = [r.getMessage() for r in caplog.records if r.name == "config"]
    assert len(warned) == 2
    assert "nope/never-1" in warned[0] and "nope/never-2" in warned[1]
