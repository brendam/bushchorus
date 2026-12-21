"""Tests for the coordinates config._deployment() gives a deployment."""
from __future__ import annotations

import config


def test_unknown_site_without_coords_does_not_keyerror():
    dep = config._deployment("nowhere-town", "spot", "nowhere-town/spot")
    assert dep["lat"] is None
    assert dep["lon"] is None
    assert dep["coords_placeholder"] is True


def test_known_site_still_gets_town_fallback(neutral_deployments):
    dep = config._deployment("site-b", "somewhere", "site-b/somewhere")
    assert dep["lat"] == config.TOWN_COORDS["site-b"][0]
    assert dep["coords_placeholder"] is True


def test_registry_stores_no_real_coordinates():
    # Every DEPLOYMENTS row carries the town placeholder. A deployment's real position is in
    # its DEPLOYMENT.txt sidecar or the WAVs' GUANO metadata.
    for dep in config.DEPLOYMENTS:
        assert dep["coords_placeholder"] is True, dep["id"]


def test_a_registry_file_gives_towns_and_deployments(tmp_path, monkeypatch):
    path = tmp_path / "deployments.local.toml"
    path.write_text('[towns]\n"site-c" = [-30.5, 140.25]\n\n'
                    '[[deployment]]\nsite = "site-c"\nlocation = "creek"\n\n'
                    '[[deployment]]\nsite = "site-c"\nlocation = "phone"\n'
                    'path = "site-c/phone-2024"\nsource = "ad-hoc"\nskip = true\n')
    towns, entries = config._read_registry(path)
    assert towns == {"site-c": (-30.5, 140.25)}
    monkeypatch.setattr(config, "TOWN_COORDS", towns)
    creek, phone = (config._from_registry(e) for e in entries)
    assert creek == config._deployment("site-c", "creek", "site-c/creek")
    assert (creek["lat"], creek["lon"]) == (-30.5, 140.25)
    assert phone == config._deployment("site-c", "phone", "site-c/phone-2024",
                                       source="ad-hoc", skip=True)


def test_the_local_registry_replaces_the_example(tmp_path, monkeypatch):
    local = tmp_path / "deployments.local.toml"
    monkeypatch.setattr(config, "LOCAL_REGISTRY", local)
    assert config._registry_file() == config.EXAMPLE_REGISTRY
    local.write_text('[[deployment]]\nsite = "site-c"\nlocation = "creek"\n')
    assert config._registry_file() == local


def test_the_shipped_example_registry_is_one_ad_hoc_deployment(monkeypatch):
    towns, entries = config._read_registry(config.EXAMPLE_REGISTRY)
    monkeypatch.setattr(config, "TOWN_COORDS", towns)
    (dep,) = (config._from_registry(e) for e in entries)
    assert dep["id"] == dep["path"] == "example-site/example-location"
    assert dep["source"] == "ad-hoc" and dep["site"] in towns


def test_the_example_is_registered_only_without_a_local_registry():
    ids = [d["id"] for d in config.DEPLOYMENTS]
    assert ("example-site/example-location" in ids) == (not config.LOCAL_REGISTRY.exists())
    assert config.PILOT_ID == ids[0]


def test_frog_skip_is_a_deployment_key(tmp_path, monkeypatch):
    path = tmp_path / "deployments.local.toml"
    path.write_text('[[deployment]]\nsite = "site-c"\nlocation = "ridge"\nfrog_skip = true\n\n'
                    '[[deployment]]\nsite = "site-c"\nlocation = "dam"\n')
    towns, entries = config._read_registry(path)
    monkeypatch.setattr(config, "TOWN_COORDS", towns)
    ridge, dam = (config._from_registry(e) for e in entries)
    assert ridge["frog_skip"] is True and dam["frog_skip"] is False
    assert config.frog_skip_ids([ridge, dam]) == ["site-c/ridge"]
