"""The detector profiles' confidence floors, read from the environment when config is imported."""
from __future__ import annotations

import importlib.util
import os

import pytest

import config

FLOORS = ("BUSHCHORUS_MIN_CONF", "BUSHCHORUS_PERCH_MIN_CONF", "BUSHCHORUS_PERCH_STORE_MIN_CONF",
          "BUSHCHORUS_BIRDNET3_MIN_CONF", "BUSHCHORUS_BIRDNET3_STORE_MIN_CONF")


def _load(monkeypatch, **values):
    """A separate copy of config, executed with the floor variables set to *values* and the
    rest unset. The config module the suite imported keeps its import-time values."""
    for name in FLOORS:
        monkeypatch.delenv(name, raising=False)
    for name, value in values.items():
        monkeypatch.setenv(name, value)
    spec = importlib.util.spec_from_file_location("config_copy", config.__file__)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_unset_floors_keep_the_defaults(monkeypatch):
    mod = _load(monkeypatch)
    assert mod.MIN_CONF == 0.5
    assert (mod.PROFILES["birds"]["min_conf"], mod.PROFILES["frogs"]["min_conf"]) == (0.5, 0.5)
    perch = mod.PROFILES["perch"]
    assert (perch["min_conf"], perch["store_min_conf"]) == (0.99, 0.999)
    birdnet3 = mod.PROFILES["birdnet3"]
    assert (birdnet3["min_conf"], birdnet3["store_min_conf"]) == (0.25, 0.5)


def test_each_floor_is_read_from_its_variable(monkeypatch):
    mod = _load(monkeypatch, BUSHCHORUS_MIN_CONF="0.6", BUSHCHORUS_PERCH_MIN_CONF="0.95",
                BUSHCHORUS_PERCH_STORE_MIN_CONF="0.995", BUSHCHORUS_BIRDNET3_MIN_CONF="0.3",
                BUSHCHORUS_BIRDNET3_STORE_MIN_CONF="0.6")
    assert (mod.PROFILES["birds"]["min_conf"], mod.PROFILES["frogs"]["min_conf"]) == (0.6, 0.6)
    perch = mod.PROFILES["perch"]
    assert (perch["min_conf"], perch["store_min_conf"]) == (0.95, 0.995)
    birdnet3 = mod.PROFILES["birdnet3"]
    assert (birdnet3["min_conf"], birdnet3["store_min_conf"]) == (0.3, 0.6)


def test_a_floor_that_is_not_a_number_names_its_variable(monkeypatch):
    with pytest.raises(ValueError, match="BUSHCHORUS_MIN_CONF"):
        _load(monkeypatch, BUSHCHORUS_MIN_CONF="high")


@pytest.mark.parametrize(("cores", "threads"), [(2, 2), (4, 4), (8, 8), (10, 8), (None, 1)])
def test_the_default_threads_never_exceed_the_machines_cores(monkeypatch, cores, threads):
    monkeypatch.setattr(os, "cpu_count", lambda: cores)
    assert _load(monkeypatch).THREADS == threads
