"""Tests for the Perch allowlist builder."""
from __future__ import annotations

import types
from pathlib import Path

import pytest

import perch_build_allowlist as pba


def _loc(lat, lon):
    """A minimal location object exposing .lat / .lon (as resolve_location returns)."""
    return types.SimpleNamespace(lat=lat, lon=lon)


# ============================ deployment_coords =================================

def test_deployment_coords_merges_same_rounded_key(monkeypatch):
    """Deployments whose coordinates round to the same two decimals share one key."""
    deps = [
        {"id": "site-a/loc-1", "site": "site-a"},
        {"id": "site-a/loc-2", "site": "site-a"},
    ]
    resolved = {
        "site-a/loc-1": _loc(-36.7612, 144.2789),
        "site-a/loc-2": _loc(-36.7588, 144.2831),
    }
    monkeypatch.setattr(pba.config, "DEPLOYMENTS", deps)
    # deployment_audio_dir() returns a Path. One that does not exist makes resolve_location()
    # get None.
    monkeypatch.setattr(pba.config, "deployment_audio_dir", lambda d: Path("/nonexistent"))
    monkeypatch.setattr(pba.config, "TOWN_COORDS", {})
    monkeypatch.setattr(pba.location, "resolve_location",
                        lambda dep, audio: resolved[dep["id"]])

    out = pba.deployment_coords()
    assert set(out.keys()) == {(-36.76, 144.28)}
    assert sorted(out[(-36.76, 144.28)]) == ["site-a/loc-1", "site-a/loc-2"]


def test_deployment_coords_excludes_skipped(monkeypatch):
    """A deployment with `skip` set is left out."""
    deps = [
        {"id": "site-a/loc-1", "site": "site-a"},
        {"id": "site-a/dupe", "site": "site-a", "skip": True},
    ]
    resolved = {"site-a/loc-1": _loc(-37.56, 143.85), "site-a/dupe": _loc(-37.56, 143.85)}
    monkeypatch.setattr(pba.config, "DEPLOYMENTS", deps)
    monkeypatch.setattr(pba.config, "deployment_audio_dir", lambda d: Path("/nonexistent"))
    monkeypatch.setattr(pba.config, "TOWN_COORDS", {})
    monkeypatch.setattr(pba.location, "resolve_location",
                        lambda dep, audio: resolved[dep["id"]])

    out = pba.deployment_coords()
    ids = [i for v in out.values() for i in v]
    assert "site-a/dupe" not in ids
    assert "site-a/loc-1" in ids


def test_deployment_coords_falls_back_to_town_coords(monkeypatch):
    """When resolve_location returns None, fall back to TOWN_COORDS[site]."""
    deps = [{"id": "site-b/loc-1", "site": "site-b"}]
    monkeypatch.setattr(pba.config, "DEPLOYMENTS", deps)
    monkeypatch.setattr(pba.config, "deployment_audio_dir", lambda d: Path("/nonexistent"))
    monkeypatch.setattr(pba.config, "TOWN_COORDS", {"site-b": (-37.56, 143.85)})
    monkeypatch.setattr(pba.location, "resolve_location", lambda dep, audio: None)

    out = pba.deployment_coords()
    assert out == {(-37.56, 143.85): ["site-b/loc-1"]}


def test_deployment_coords_drops_dep_with_no_coords(monkeypatch):
    """A deployment with neither a resolved location nor a town coord is dropped."""
    deps = [{"id": "nowhere/spot", "site": "nowhere-town"}]
    monkeypatch.setattr(pba.config, "DEPLOYMENTS", deps)
    monkeypatch.setattr(pba.config, "deployment_audio_dir", lambda d: Path("/nonexistent"))
    monkeypatch.setattr(pba.config, "TOWN_COORDS", {})
    monkeypatch.setattr(pba.location, "resolve_location", lambda dep, audio: None)

    out = pba.deployment_coords()
    ids = [i for v in out.values() for i in v]
    assert "nowhere/spot" not in ids
    assert out == {}


# ============================== build_lists ====================================
# build_lists() calls the module-global source_* names, so we patch them on `pba`.

def _patch_sources(monkeypatch, **fakes):
    for name, fn in fakes.items():
        monkeypatch.setattr(pba, name, fn)


@pytest.mark.parametrize("label, taxa_keyword", [("ala", "taxa"), ("inat", "iconic_taxa")])
def test_build_lists_occurrence_source_gets_radius_count_floor_and_taxa(
        monkeypatch, label, taxa_keyword):
    seen = []
    def fake_source(lat, lon, radius, *, min_count=1, get_json=None, **kw):
        seen.append((radius, min_count, kw))
        return {"Corvus coronoides"}
    _patch_sources(monkeypatch, **{f"source_{label}": fake_source})

    names, prov = pba.build_lists(
        [(-37.56, 143.85)], [label], radius=25, min_count=2,
        sf_thresh=0.01, taxa=("Aves",), curated_path=None)
    assert names == {"Corvus coronoides"}
    assert seen == [(25, 2, {taxa_keyword: ("Aves",)})]
    assert prov == {label: {"Corvus coronoides"}}


def test_build_lists_source_toggles_skip_disabled(monkeypatch):
    """A source missing from *enabled* is never called."""
    calls = []
    _patch_sources(
        monkeypatch,
        source_inat=lambda *a, **k: {"Corvus coronoides"},
        source_birdnet=lambda *a, **k: {"Cacatua galerita"},
        source_vicfrognet=lambda *a, **k: calls.append("vicfrognet") or set(),
        source_curated=lambda *a, **k: calls.append("curated") or set(),
    )
    names, prov = pba.build_lists(
        [(-37.56, 143.85)], ["inat", "birdnet"], radius=25, min_count=2,
        sf_thresh=0.01, taxa=("Aves",), curated_path="x")
    assert calls == []
    assert "Corvus coronoides" in names and "Cacatua galerita" in names


def test_build_lists_vicfrognet_any_position(monkeypatch):
    """The vicfrognet names are added at any position, with no warning."""
    _patch_sources(monkeypatch,
                   source_vicfrognet=lambda **k: {"Litoria ewingii"})
    warnings = []
    names, prov = pba.build_lists(
        [(10.0, 10.0)], ["vicfrognet"], radius=25, min_count=2,
        sf_thresh=0.01, taxa=("Aves",), curated_path=None,
        warn=warnings.append)
    assert "Litoria ewingii" in names
    assert warnings == []


def test_build_lists_graceful_source_failure(monkeypatch):
    """A source that raises is skipped with a warning. The other sources still contribute."""
    def boom(*a, **k):
        raise RuntimeError("birdnet not installed")
    _patch_sources(monkeypatch,
                   source_ala=lambda lat, lon, radius, **k: {"Corvus coronoides"},
                   source_birdnet=boom)
    warnings = []
    names, prov = pba.build_lists(
        [(-37.56, 143.85)], ["ala", "birdnet"], radius=25, min_count=2,
        sf_thresh=0.01, taxa=("Aves",), curated_path=None,
        warn=warnings.append)
    assert "Corvus coronoides" in names
    assert any("BirdNET source failed" in w for w in warnings)


def test_build_lists_applies_alias_redirect(monkeypatch):
    """A name in the alias table is rewritten to its Perch label before unioning."""
    _patch_sources(monkeypatch,
                   source_ala=lambda lat, lon, radius, **k: {"Canis familiaris"})
    names, prov = pba.build_lists(
        [(-37.56, 143.85)], ["ala"], radius=25, min_count=2,
        sf_thresh=0.01, taxa=("Aves",), curated_path=None,
        aliases={"Canis familiaris": "Canis lupus"})
    assert "Canis lupus" in names and "Canis familiaris" not in names


# ========================== intersect_and_write ================================

def test_intersect_and_write(tmp_path):
    """The names, intersected with the Perch classes, are written as a file load_allowlist()
    reads. A name that matches no class goes to the unmatched list."""
    import perch_infer
    names = {"Corvus coronoides", "Notin Perch"}
    prov = {"ala": {"Corvus coronoides", "Notin Perch"}}
    perch = {"Corvus coronoides", "Litoria ewingii", "Dacelo novaeguineae"}

    allow, unm = pba.intersect_and_write(
        names, prov, perch, tmp_path,
        meta=dict(profile="test", enabled=["ala"], radius=25, min_count=2, sf_thresh=0.01))

    assert allow == ["Corvus coronoides"]
    assert "Notin Perch" in unm["ala"]
    # load_allowlist() skips the `#` header lines intersect_and_write() writes.
    assert perch_infer.load_allowlist(tmp_path / "allowlist.txt") == {"Corvus coronoides"}
    # provenance header present
    assert "profile=test" in (tmp_path / "allowlist.txt").read_text()


def test_perch_profile_allowlist_matches_written_file():
    """The perch profile reads the allowlist.txt that intersect_and_write() writes."""
    assert pba.config.PROFILES["perch"]["allowlist"].name == "allowlist.txt"


def test_main_takes_an_explicit_zero_over_the_default(capsys):
    pba.main(["--lat", "1", "--lng", "2", "--radius", "0",
              "--inat-min-count", "0", "--sf_thresh", "0", "--print-sources"])
    out = capsys.readouterr().out
    assert "radius=0.0km  min_count=0  sf_thresh=0.0 " in out
