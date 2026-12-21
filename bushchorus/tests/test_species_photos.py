"""Tests for step08_species_photos: the names searched and how a photo is saved."""
from __future__ import annotations

from pathlib import Path

import step08_species_photos as mod


def test_candidate_names_expands_an_or_label_and_drops_genus_only_names():
    assert mod.candidate_names("Litoria ewingii or verreauxii") == \
        ["Litoria ewingii", "Litoria verreauxii"]
    assert mod.candidate_names("Litoria sp.") == []
    assert mod.candidate_names("Litoria spp.") == []
    assert mod.candidate_names("Crinia signifera") == ["Crinia signifera"]


def test_photo_suffix_follows_the_url():
    assert mod.photo_suffix("https://x/a/Frog.png") == ".png"
    assert mod.photo_suffix("https://x/a/Frog.JPG?width=300") == ".jpg"
    assert mod.photo_suffix("https://x/a/photo") == ".jpg"


def _ph(url="https://x/Frog.png", source="commons"):
    return {"image_url": url, "license": "CC BY 4.0", "author": "A", "source": source,
            "page_url": "https://x/page"}


def test_save_photo_replaces_the_old_file_only_after_the_download(tmp_path, monkeypatch):
    folder = tmp_path / "Crinia_signifera"
    folder.mkdir()
    old = folder / "_PHOTO_Crinia_signifera_wiki.jpg"
    old.write_bytes(b"old")

    def fail(url, dest, **kw):
        raise OSError("network down")
    monkeypatch.setattr(mod.netfetch, "download_file", fail)
    try:
        mod.save_photo(folder, "Crinia signifera", "Froglet", _ph())
    except OSError:
        pass
    assert old.read_bytes() == b"old"

    def ok(url, dest, **kw):
        Path(dest).write_bytes(b"new")
    monkeypatch.setattr(mod.netfetch, "download_file", ok)
    out = mod.save_photo(folder, "Crinia signifera", "Froglet", _ph())
    assert out.name == "_PHOTO_Crinia_signifera_commons.png" and out.read_bytes() == b"new"
    assert not old.exists() and not list(folder.glob("*.part"))
    assert (folder / "_PHOTO_source.txt").read_text().startswith("Species: Froglet")


def test_find_photo_reports_a_failed_common_name_fallback(monkeypatch, capsys):
    for fn in ("wikipedia_photo", "inat_observation_photo", "commons_image_search",
               "inat_photo"):
        monkeypatch.setattr(mod, fn, lambda name: None)

    def boom(name):
        raise OSError("inat down")
    monkeypatch.setattr(mod, "inat_observation_photo", boom)
    assert mod.find_photo("Genus species", "A Frog") is None
    assert "inat_observation_photo failed for 'A Frog'" in capsys.readouterr().out
