"""Tests that the scripts share the species-folder helpers in references.py.

The safe, AUDIO_EXTS and species_folder checks assert identity, so a copied definition fails.
"""
from __future__ import annotations

import importlib

import pytest

import references
import step07_vicfrognet_reference_clips
from conftest import require_script

# --- one safe() -----------------------------------------------------------------

SAFE_MODULES = ["step08_species_photos"]


@pytest.mark.parametrize("name", SAFE_MODULES)
def test_scripts_use_the_shared_safe(name):
    mod = importlib.import_module(name)
    assert mod.safe is references.safe


def test_clips_cache_uses_the_shared_safe():
    from webapp import clips_cache
    assert clips_cache.safe is references.safe


def test_frog_reference_clips_uses_the_shared_safe():
    assert step07_vicfrognet_reference_clips.safe is references.safe


# --- one AUDIO_EXTS -------------------------------------------------------------

@pytest.mark.parametrize("name", ["reference_restore_originals",
                                  "step07_vicfrognet_reference_clips"])
def test_scripts_use_the_shared_audio_exts(name):
    require_script(name)
    assert importlib.import_module(name).AUDIO_EXTS is references.AUDIO_EXTS


# --- species_folder() -----------------------------------------------------------

@pytest.mark.parametrize("name", ["reference_licence_audit", "reference_restore_originals",
                                  "reference_archive"])
def test_scripts_use_the_shared_species_folder(name):
    require_script(name)
    assert importlib.import_module(name).species_folder is references.species_folder


def test_species_folder_names_the_folder_with_safe(monkeypatch, tmp_path):
    import config
    monkeypatch.setattr(config, "clips_dir", lambda profile: tmp_path / profile)
    # safe() drops the trailing dot that a space-to-underscore replace keeps.
    assert references.species_folder("birds", "Crinia sp.") == tmp_path / "birds" / "Crinia_sp"


def test_safe_and_replace_agree_on_a_plain_binomial():
    assert references.safe("Crinia signifera") == "Crinia signifera".replace(" ", "_")
