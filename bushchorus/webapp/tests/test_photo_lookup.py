"""Tests for the species photo and reference-call file lookups and their credits in app.py."""
from __future__ import annotations

from webapp import app


def test_photo_file_skips_source_txt(tmp_path, monkeypatch):
    monkeypatch.setattr(app.config, "clips_dir", lambda profile: tmp_path / profile)
    d = tmp_path / "birds" / app.clips_cache.safe("Menura novaehollandiae")
    d.mkdir(parents=True)
    (d / "_PHOTO_source.txt").write_text("attribution")
    img = d / "_PHOTO_Menura_novaehollandiae_iNat-obs.jpg"
    img.write_bytes(b"\xff\xd8\xff")  # JPEG start-of-image bytes
    found = app._photo_file("birds", "Menura novaehollandiae")
    assert found == img


def test_photo_file_none_when_only_sidecar(tmp_path, monkeypatch):
    monkeypatch.setattr(app.config, "clips_dir", lambda profile: tmp_path / profile)
    d = tmp_path / "birds" / app.clips_cache.safe("Some Bird")
    d.mkdir(parents=True)
    (d / "_PHOTO_source.txt").write_text("attribution but no image")
    assert app._photo_file("birds", "Some Bird") is None


def test_reference_audio_must_revalidate(tmp_path, monkeypatch):
    """/audio/reference sends Cache-Control: no-cache. A reference whose file changes keeps its URL
    (`clip_index`)."""
    d = tmp_path / "birds" / app.clips_cache.safe("Corvus coronoides")
    d.mkdir(parents=True)
    ref = d / "_REFERENCE_Corvus_coronoides_XC816302_3.mp3"
    ref.write_bytes(b"ID3")
    monkeypatch.setattr(app.config, "clips_dir", lambda profile: tmp_path / profile)
    monkeypatch.setattr(app.db, "scientific_for", lambda p, c: "Corvus coronoides")
    resp = app.audio_reference("birds", "Australian Raven", clip_index=0)
    assert "no-cache" in resp.headers.get("cache-control", "")


def test_fmt_license_normalises_inat_codes():
    assert app._fmt_license("cc-by") == "CC BY"
    assert app._fmt_license("cc-by-sa") == "CC BY-SA"
    assert app._fmt_license("cc0") == "CC0"
    assert app._fmt_license("CC BY 4.0") == "CC BY 4.0"  # an already short value passes through


def test_clean_author_trims_inat_boilerplate():
    assert app._clean_author("(c) Tim, some rights reserved (CC BY)") == "Tim"
    assert app._clean_author("no rights reserved") == ""  # the CC0 text leaves no name
    assert app._clean_author("A Photographer") == "A Photographer"


def test_photo_credit_reads_csv(tmp_path, monkeypatch):
    monkeypatch.setattr(app.config, "reports_dir", lambda profile: tmp_path / profile)
    d = tmp_path / "birds"
    d.mkdir(parents=True)
    (d / "photo_sources.csv").write_text(
        "common_name,scientific_name,source,license,author,page_url,file\n"
        'Superb Lyrebird,Menura novaehollandiae,iNat-obs,cc-by,'
        '"(c) Tim, some rights reserved (CC BY)",'
        "https://www.inaturalist.org/observations/1,x.jpg\n")
    c = app._photo_credit("birds", "Menura novaehollandiae")
    assert c == {"author": "Tim", "license": "CC BY",
                 "page_url": "https://www.inaturalist.org/observations/1",
                 "source": "iNat-obs"}
    assert app._photo_credit("birds", "Nonexistent species") is None


def test_short_license_url_and_token_forms():
    assert app._short_license("http://creativecommons.org/licenses/by/4.0/") == "CC BY 4.0"
    assert (app._short_license("http://creativecommons.org/licenses/by-nc-sa/4.0/")
            == "CC BY-NC-SA 4.0")
    assert app._short_license("CC-BY-4.0") == "CC BY 4.0"
    assert app._short_license("cc0") == "CC0"
    assert app._short_license("http://creativecommons.org/publicdomain/zero/1.0/") == "CC0"
    assert app._short_license("") == ""
    assert app._short_license("All rights reserved") == "All rights reserved"  # passthrough


def test_reference_files_returns_all_sorted_excluding_sidecar(tmp_path, monkeypatch):
    monkeypatch.setattr(app.config, "clips_dir", lambda profile: tmp_path / profile)
    d = tmp_path / "birds" / app.clips_cache.safe("Corcorax melanorhamphos")
    d.mkdir(parents=True)
    (d / "_REFERENCE_source.txt").write_text("attribution")
    for i in (1, 2, 3):
        (d / f"_REFERENCE_Corcorax_melanorhamphos_XC{i}_{i}.mp3").write_bytes(b"ID3")
    files = app._reference_files("birds", "Corcorax melanorhamphos")
    assert [p.name for p in files] == [
        "_REFERENCE_Corcorax_melanorhamphos_XC1_1.mp3",
        "_REFERENCE_Corcorax_melanorhamphos_XC2_2.mp3",
        "_REFERENCE_Corcorax_melanorhamphos_XC3_3.mp3"]
    assert app._reference_file("birds", "Corcorax melanorhamphos") == files[0]


def test_reference_files_ignores_partial_downloads_and_junk(tmp_path, monkeypatch):
    """Only files ending in a REFERENCE_AUDIO_EXTS extension are served."""
    monkeypatch.setattr(app.config, "clips_dir", lambda profile: tmp_path / profile)
    d = tmp_path / "birds" / app.clips_cache.safe("Cacatua tenuirostris")
    d.mkdir(parents=True)
    for i in (1, 3):
        (d / f"_REFERENCE_Cacatua_tenuirostris_XC{i}_{i}.mp3").write_bytes(b"ID3")
    (d / "_REFERENCE_Cacatua_tenuirostris_XC2_2.mp3.part").write_bytes(b"ID3trunc")
    (d / "_REFERENCE_Cacatua_tenuirostris_XC4_4.mp3~").write_bytes(b"ID3")
    files = app._reference_files("birds", "Cacatua tenuirostris")
    assert [p.name for p in files] == [
        "_REFERENCE_Cacatua_tenuirostris_XC1_1.mp3",
        "_REFERENCE_Cacatua_tenuirostris_XC3_3.mp3"]


def test_reference_files_resolves_across_synonym_folder(tmp_path, monkeypatch,
                                                        synonym_table):
    # the folder has the synonym's name, and the lookup is given the canonical name
    monkeypatch.setattr(app.config, "clips_dir", lambda profile: tmp_path / profile)
    d = tmp_path / "birds" / app.clips_cache.safe("Calyptorhynchus funereus")
    d.mkdir(parents=True)
    (d / "_REFERENCE_Calyptorhynchus_funereus_XC9_1.mp3").write_bytes(b"ID3")
    assert app.db.canonical_sci("Calyptorhynchus funereus") == "Zanda funerea"
    found = app._reference_files("birds", "Zanda funerea")
    assert len(found) == 1 and found[0].name.startswith("_REFERENCE_Calyptorhynchus")


def test_reference_clip_credits_per_clip_and_csv_excluded(tmp_path, monkeypatch):
    # credits join on the sidecar's `file` column, in _reference_files() order
    monkeypatch.setattr(app.config, "clips_dir", lambda profile: tmp_path / profile)
    d = tmp_path / "birds" / app.clips_cache.safe("Corcorax melanorhamphos")
    d.mkdir(parents=True)
    for i in (1, 2):
        (d / f"_REFERENCE_Corcorax_melanorhamphos_XC{i}_{i}.mp3").write_bytes(b"ID3")
    (d / "_REFERENCE_credits.csv").write_text(
        "file,attribution,license,record,source\n"
        "_REFERENCE_Corcorax_melanorhamphos_XC1_1.mp3,"
        "A One (Xeno-canto XC1)|//creativecommons.org/licenses/by-nc-sa/4.0/,"
        "//creativecommons.org/licenses/by-nc-sa/4.0/,https://xeno-canto.org/1,XC\n"
        "_REFERENCE_Corcorax_melanorhamphos_XC2_2.mp3,"
        "B Two (Xeno-canto XC2),,https://xeno-canto.org/2,XC\n")
    # _REFERENCE_credits.csv matches the _REFERENCE_* prefix and is dropped by its extension
    files = app._reference_files("birds", "Corcorax melanorhamphos")
    assert all(f.suffix == ".mp3" for f in files) and len(files) == 2
    credits = app._reference_clip_credits("birds", "Corcorax melanorhamphos")
    assert [c["record"] for c in credits] == ["https://xeno-canto.org/1",
                                              "https://xeno-canto.org/2"]
    assert "A One (Xeno-canto XC1)" in credits[0]["display"]


def test_reference_file_skips_txt(tmp_path, monkeypatch):
    monkeypatch.setattr(app.config, "clips_dir", lambda profile: tmp_path / profile)
    d = tmp_path / "birds" / app.clips_cache.safe("Menura novaehollandiae")
    d.mkdir(parents=True)
    (d / "_REFERENCE_source.txt").write_text("attribution")
    ref = d / "_REFERENCE_call.mp3"
    ref.write_bytes(b"\xff\xfb")
    assert app._reference_file("birds", "Menura novaehollandiae") == ref


def test_reference_file_none_when_only_txt(tmp_path, monkeypatch):
    monkeypatch.setattr(app.config, "clips_dir", lambda profile: tmp_path / profile)
    d = tmp_path / "birds" / app.clips_cache.safe("Some Bird")
    d.mkdir(parents=True)
    (d / "_REFERENCE_source.txt").write_text("attribution only")
    assert app._reference_file("birds", "Some Bird") is None


def test_reference_credit_reads_csv_and_shortens_license(tmp_path, monkeypatch):
    monkeypatch.setattr(app.config, "reports_dir", lambda profile: tmp_path / profile)
    d = tmp_path / "birds"
    d.mkdir(parents=True)
    lic = "http://creativecommons.org/licenses/by/4.0/"
    attribution = f"Tim Smith {lic}"
    (d / "reference_sources.csv").write_text(
        "common_name,scientific_name,source,license,attribution,record,file\n"
        f"Superb Lyrebird,Menura novaehollandiae,xeno-canto,{lic},"
        f"{attribution},https://xeno-canto.org/12345,SL.mp3\n")
    c = app._reference_credit("birds", "Menura novaehollandiae")
    assert c is not None
    assert c["license"] == "CC BY 4.0"
    assert c["display"] == attribution.replace(lic, "CC BY 4.0")
    assert c["source"] == "xeno-canto"
    assert app._reference_credit("birds", "Nonexistent species") is None
