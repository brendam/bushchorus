"""Tests for the aggregate caches behind the index page and its charts."""
from __future__ import annotations

import copy
import os

from webapp import charts, db, settings
from webapp.tests._helpers import LOC_1


def _count_connects(monkeypatch) -> list:
    """Wrap db.connect to record each call's profile. charts.py opens its stores
    through it too."""
    calls: list = []
    orig = db.connect

    def counted(profile):
        calls.append(profile)
        return orig(profile)

    monkeypatch.setattr(db, "connect", counted)
    return calls


def _bump_mtime(path) -> None:
    st = os.stat(path)
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))


# --- db.species_rows_for_class ---------------------------------------------------
def test_species_rows_for_class_is_cached_until_store_changes(birds_store, monkeypatch):
    calls = _count_connects(monkeypatch)
    r1 = db.species_rows_for_class("bird", None)
    n1 = len(calls)
    assert n1 > 0
    r2 = db.species_rows_for_class("bird", None)
    assert len(calls) == n1
    assert r2 == r1
    _bump_mtime(birds_store)
    db.species_rows_for_class("bird", None)
    assert len(calls) > n1


def test_species_rows_cache_returns_fresh_copies(birds_store):
    rows = db.species_rows_for_class("bird", None)
    pristine = copy.deepcopy(rows)
    # Editing the nested counts dict checks the copy is deep.
    rows[0]["accept"] = 99
    rows[0]["counts"]["birds"] = 12345
    rows.sort(key=lambda r: r["common_name"])
    assert db.species_rows_for_class("bird", None) == pristine


def test_species_rows_cache_keys_on_scope(birds_store):
    all_rows = db.species_rows_for_class("bird", None)
    loc1_rows = db.species_rows_for_class("bird", [LOC_1])
    assert sum(r["total"] for r in loc1_rows) < sum(r["total"] for r in all_rows)


# --- charts: /api/charts/index + /api/charts/index/events ------------------------
def test_index_charts_cached_until_store_changes(birds_store, monkeypatch):
    calls = _count_connects(monkeypatch)
    c1 = charts.index_charts("bird", None)
    n1 = len(calls)
    assert n1 > 0
    c2 = charts.index_charts("bird", None)
    assert len(calls) == n1
    assert c2 == c1
    # Each call returns a copy of the cached payload.
    c2["top_species"]["labels"].append("bogus")
    assert charts.index_charts("bird", None) == c1
    _bump_mtime(birds_store)
    charts.index_charts("bird", None)
    assert len(calls) > n1


def test_index_events_cached_until_store_changes(birds_store, monkeypatch):
    calls = _count_connects(monkeypatch)
    e1 = charts.index_events("bird", None)
    n1 = len(calls)
    assert n1 > 0
    e2 = charts.index_events("bird", None)
    assert len(calls) == n1
    assert e2 == e1
    _bump_mtime(birds_store)
    charts.index_events("bird", None)
    assert len(calls) > n1


def _inventory_row(size_bytes: int) -> str:
    return ("deployment_id,source,skip,sample_rate,size_bytes\n"
            f"{LOC_1},audiomoth,False,32000,{size_bytes}\n")


def test_index_charts_invalidated_by_inventory(birds_store, tmp_path, monkeypatch):
    """effort_hours reads reports/inventory.csv, so the chart cache also keys on that file."""
    reports = tmp_path / "reports"
    reports.mkdir()
    monkeypatch.setattr(settings.config, "REPORTS", reports)
    inv = reports / "inventory.csv"
    # (size - 44-byte header) / (32000 Hz * 2 bytes) = 3600 s -> 1.0 h
    inv.write_text(_inventory_row(230_400_044))
    c1 = charts.index_charts("bird", None)
    assert c1["effort_hours"]["values"] == [1.0]
    inv.write_text(_inventory_row(460_800_044))
    _bump_mtime(inv)  # same file size, so only the mtime can move the stamp
    c2 = charts.index_charts("bird", None)
    assert c2["effort_hours"]["values"] == [2.0]


# --- verdicts stay live over the cached rows --------------------------------------
def test_verdict_counts_stay_live_over_cached_rows(birds_store, review_dir):
    from webapp import app as appmod
    from webapp import reviews
    reviews.init_db()
    r1 = {r["common_name"]: r["reviewed"]
          for r in appmod._ordered_species("bird", settings.SCOPE_ALL, "frequency")}
    assert r1["Australian Magpie"] == 0
    reviews.set_verdict(profile="birds", deployment_id=LOC_1, file="f1.WAV",
                        start_s=39.0, scientific_name="Gymnorhina tibicen",
                        common_name="Australian Magpie", confidence=0.88,
                        verdict="accept")
    r2 = {r["common_name"]: r["reviewed"]
          for r in appmod._ordered_species("bird", settings.SCOPE_ALL, "frequency")}
    assert r2["Australian Magpie"] == 1


# --- lifespan pre-warm -------------------------------------------------------------
def test_warm_caches_prefills_default_scope(birds_store, monkeypatch):
    from webapp import app as appmod
    # No cache_clear(): the caches key on store_stamp, and birds_store gives each test
    # its own store.
    appmod.warm_caches()
    calls = _count_connects(monkeypatch)
    scope_ids = settings.scope_deployment_ids(settings.DEFAULT_SCOPE)
    for cls in db.classes_with_data():
        db.species_rows_for_class(cls, scope_ids)
        charts.index_charts(cls, scope_ids)
        charts.index_events(cls, scope_ids)
    assert calls == []


# --- db.all_clip_candidates and db.species_detail_by_sci: the species page's pool -------
_THORNBILL = "Acanthiza reguloides"


def test_all_clip_candidates_cached_until_store_changes(birds_store, monkeypatch):
    calls = _count_connects(monkeypatch)
    r1 = db.all_clip_candidates(["birds"], _THORNBILL, None)
    n1 = len(calls)
    assert n1 > 0 and r1
    r2 = db.all_clip_candidates(["birds"], _THORNBILL, None)
    assert len(calls) == n1
    assert r2 == r1
    assert len(db.all_clip_candidates(["birds"], _THORNBILL, [LOC_1])) < len(r1)
    _bump_mtime(birds_store)
    db.all_clip_candidates(["birds"], _THORNBILL, None)
    assert len(calls) > n1


def test_species_detail_by_sci_cached_until_store_changes(birds_store, monkeypatch):
    calls = _count_connects(monkeypatch)
    d1 = db.species_detail_by_sci("birds", [_THORNBILL], None)
    n1 = len(calls)
    assert n1 > 0 and d1 is not None
    pristine = copy.deepcopy(d1)
    d1["locations"].clear()
    d2 = db.species_detail_by_sci("birds", [_THORNBILL], None)
    assert len(calls) == n1
    assert d2 == pristine
    _bump_mtime(birds_store)
    db.species_detail_by_sci("birds", [_THORNBILL], None)
    assert len(calls) > n1


def test_deployments_in_store_cached_until_store_changes(birds_store, monkeypatch):
    calls = _count_connects(monkeypatch)
    d1 = db.deployments_in_store("birds")
    n1 = len(calls)
    assert n1 > 0 and d1
    d1.append("not-a-deployment")
    d2 = db.deployments_in_store("birds")
    assert len(calls) == n1 and "not-a-deployment" not in d2
    _bump_mtime(birds_store)
    db.deployments_in_store("birds")
    assert len(calls) > n1
