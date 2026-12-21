"""Fixtures shared by both test trees, tests/ and webapp/tests/."""
from __future__ import annotations

import pytest

import config
from webapp.tests._helpers import ADHOC, LOC_1, LOC_2, LOC_3, NEUTRAL_TOWN_COORDS


@pytest.fixture
def neutral_deployments(monkeypatch):
    """Replace the deployment registry with the neutral sites in webapp/tests/_helpers.py
    and return it.

    Patches config.DEPLOYMENTS, config.TOWN_COORDS and settings.BATCH_DEPLOYMENTS, which
    settings copies at import."""
    from webapp import settings

    monkeypatch.setattr(config, "TOWN_COORDS", NEUTRAL_TOWN_COORDS)
    deps = [
        config._deployment("site-a", "loc-1", LOC_1),
        config._deployment("site-a", "loc-2", LOC_2),
        config._deployment("site-a", "loc-3", LOC_3),
        config._deployment("site-b", "loc-1", ADHOC, source="ad-hoc"),
    ]
    monkeypatch.setattr(config, "DEPLOYMENTS", deps)
    monkeypatch.setattr(settings, "BATCH_DEPLOYMENTS",
                        [d["id"] for d in deps if not d["skip"]])
    return deps


@pytest.fixture(autouse=True)
def _unknown_deployment_guard(request, monkeypatch):
    """Fails any test that looks up a deployment id config.find_deployment() does not know."""
    if request.node.get_closest_marker("unknown_deployment"):
        yield
        return
    misses: list[str] = []
    find = config.find_deployment

    def recording(dep_id: str) -> dict | None:
        dep = find(dep_id)
        if dep is None:
            misses.append(dep_id)
        return dep

    monkeypatch.setattr(config, "find_deployment", recording)
    yield
    if misses:
        pytest.fail(f"unknown deployment ids looked up: {sorted(set(misses))}")
