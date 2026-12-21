"""Tests for the neutral_deployments fixture in bushchorus/conftest.py."""
from __future__ import annotations

import pytest

import config
from webapp import settings
from webapp.tests._helpers import ADHOC, LOC_1, LOC_2, LOC_3, NEUTRAL_TOWN_COORDS

_REAL_IDS = [d["id"] for d in config.DEPLOYMENTS]


def test_neutral_ids_resolve(neutral_deployments):
    for dep_id in (LOC_1, LOC_2, LOC_3, ADHOC):
        assert config.get_deployment(dep_id)["id"] == dep_id
    assert config.get_deployment(ADHOC)["source"] == "ad-hoc"


def test_real_ids_do_not_resolve(neutral_deployments):
    for dep_id in _REAL_IDS:
        with pytest.raises(KeyError):
            config.get_deployment(dep_id)


def test_town_fallback_is_the_neutral_town(neutral_deployments):
    dep = config.get_deployment(LOC_1)
    assert (dep["lat"], dep["lon"]) == NEUTRAL_TOWN_COORDS["site-a"]
    assert dep["coords_placeholder"] is True


def test_timezone_is_melbourne(neutral_deployments):
    for dep in neutral_deployments:
        assert config.deployment_tz(dep).key == "Australia/Melbourne"


def test_batch_deployments_follow(neutral_deployments):
    assert settings.BATCH_DEPLOYMENTS == [LOC_1, LOC_2, LOC_3, ADHOC]
