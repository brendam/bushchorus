"""Tests for the per-species reference fetch run in step06_reference_calls.

The Xeno-canto v3 fetcher raises, so a test that reaches the real API fails.
"""
from __future__ import annotations

import csv
import sqlite3
import sys
from pathlib import Path

import audio_validate
import step06_reference_calls as mod

CC = "https://creativecommons.org/licenses/by-nc-sa/4.0/"


# --------------------------------------------------------------------------- helpers

def _store(path: Path, rows: list[tuple[str, str]]) -> Path:
    """A detections store at *path* holding *rows*, each with blank coordinates."""
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE detections (scientific_name TEXT, common_name TEXT, "
                "deployment_id TEXT, lat, lon)")
    con.executemany("INSERT INTO detections VALUES (?, ?, 'dep', '', '')", rows)
    con.commit()
    con.close()
    return path


def _candidate(rec_id: str = "1", *, source: str = "XC", common: str = "",
               ctype: str = "call") -> dict:
    """A find_references() result for one Xeno-canto recording."""
    return {"source": source, "id": rec_id,
            "audio_url": f"https://example.invalid/{source}{rec_id}.mp3",
            "attribution": f"A Recordist (Xeno-canto {source}{rec_id}), CC-BY-NC-SA",
            "license": CC, "obs_url": f"https://xeno-canto.org/{rec_id}",
            "type": ctype, "region": "Australia", "common": common}


def _wire(mod, monkeypatch, tmp_path, *, species: list[tuple[str, str]],
          argv: list[str] | None = None):
    """Point config's paths into *tmp_path*, stub the network and the audio check, and set
    sys.argv."""
    db = _store(tmp_path / "detections.sqlite", species)
    clips = tmp_path / "clips"
    reports = tmp_path / "reports"
    for profile in mod.config.PROFILES:
        (clips / profile).mkdir(parents=True, exist_ok=True)
        (reports / profile).mkdir(parents=True, exist_ok=True)
    rejects = tmp_path / "reference_rejects.csv"

    monkeypatch.setattr(mod.config, "db_path", lambda profile=None: db)
    monkeypatch.setattr(mod.config, "clips_dir", lambda profile=None: clips / profile)
    monkeypatch.setattr(mod.config, "reports_dir",
                        lambda profile=None: reports / profile)
    monkeypatch.setattr(mod.config, "reference_rejects_path", lambda: rejects)
    monkeypatch.setattr(mod.config, "species_common_path",
                        lambda: tmp_path / "species_common.csv")
    monkeypatch.setattr(mod.config, "species_class_path",
                        lambda: tmp_path / "species_class.csv")
    monkeypatch.setattr(mod.config, "name_aliases_path",
                        lambda: tmp_path / "name_aliases.csv")

    def _download(url, dest, **kwargs):
        Path(dest).parent.mkdir(parents=True, exist_ok=True)
        Path(dest).write_bytes(b"ID3fake-audio-bytes")

    def _validate(path, **kwargs):
        return audio_validate.CheckResult(
            clip_id=str(kwargs.get("clip_id", "")),
            source=str(kwargs.get("source", "")),
            scientific_name=str(kwargs.get("scientific_name", "")),
            profile=str(kwargs.get("profile", "")),
            path=Path(path), original_name=Path(path).name,
            verdict="ok", accepted=True)

    def _never(*a, **k):
        raise AssertionError("the XC v3 API must not be reached")

    monkeypatch.setattr(mod.netfetch, "download_file", _download)
    monkeypatch.setattr(mod.audio_validate, "validate_saved_audio", _validate)
    monkeypatch.setattr(mod.xc_api, "xeno_canto_v3_reference", _never)
    monkeypatch.setattr(sys, "argv",
                        argv or ["step06_reference_calls.py", "--profile", "birds"])
    return {"clips": clips / "birds", "reports": reports / "birds", "db": db,
            "tmp": tmp_path}


def _read_csv(path: Path) -> list[dict]:
    with path.open(newline="") as fh:
        return list(csv.DictReader(fh))


# ---------------------------------------------------------------------------- main()


def test_main_ranks_by_the_deployment_sites_in_the_store(tmp_path, monkeypatch,
                                                          no_real_sleep):
    """main() passes find_references each distinct site in the profile's detections store."""
    env = _wire(mod, monkeypatch, tmp_path, species=[("Genus species", "Test Bird")])
    con = sqlite3.connect(env["db"])
    con.executemany("INSERT INTO detections VALUES ('Genus species', 'Test Bird', ?, ?, ?)",
                    [("a", -36.76, 144.28), ("b", -37.56, 143.85)])
    con.commit()
    con.close()
    seen = []

    def _find(*a, **k):
        seen.append(k.get("sites"))
        return [_candidate("1")]
    monkeypatch.setattr(mod, "find_references", _find)

    mod.main()

    assert [sorted(s) for s in seen] == [[(-37.56, 143.85), (-36.76, 144.28)]]


def test_main_combines_the_sites_of_every_profile_store(tmp_path, monkeypatch,
                                                       no_real_sleep):
    env = _wire(mod, monkeypatch, tmp_path, species=[("Genus species", "Test Bird")])
    other = _store(tmp_path / "other.sqlite", [])
    con = sqlite3.connect(other)
    con.execute("INSERT INTO detections VALUES ('Other sp', 'Other', 'z', -16.9, 145.8)")
    con.commit()
    con.close()
    monkeypatch.setattr(mod.config, "db_path",
                        lambda profile=None: env["db"] if profile == "birds" else other)
    seen = []

    def _find(*a, **k):
        seen.append(k.get("sites"))
        return [_candidate("1")]
    monkeypatch.setattr(mod, "find_references", _find)

    mod.main()

    assert [list(s) for s in seen] == [[(-16.9, 145.8)]]

def test_one_species_fetched_end_to_end(tmp_path, monkeypatch, capsys,
                                        no_real_sleep):
    """main() saves one species' clip with its credits and sidecar, writes its manifest row
    and pauses once."""
    env = _wire(mod, monkeypatch, tmp_path, species=[("Genus species", "Test Bird")])
    monkeypatch.setattr(mod, "find_references",
                        lambda *a, **k: [_candidate("1")])

    mod.main()

    folder = env["clips"] / "Genus_species"
    clip = folder / "_REFERENCE_Genus_species_XC1_1.mp3"
    assert clip.exists(), sorted(p.name for p in folder.glob("*"))
    credits = _read_csv(folder / "_REFERENCE_credits.csv")
    assert [r["file"] for r in credits] == [clip.name]
    assert credits[0]["license"] == CC
    assert (folder / "_REFERENCE_source.txt").exists()

    manifest = _read_csv(env["reports"] / "reference_sources.csv")
    assert [r["scientific_name"] for r in manifest] == ["Genus species"]
    assert manifest[0]["file"] == clip.name and manifest[0]["n_clips"] == "1"

    out = capsys.readouterr().out
    assert "downloaded 1, missing 0" in out
    assert no_real_sleep == [1.0], "one pause for each downloaded clip"


def test_existing_reference_is_kept_without_force(tmp_path, monkeypatch, capsys):
    """A species folder that already holds a reference is not re-fetched, and its manifest
    row is rebuilt from the sidecar."""
    env = _wire(mod, monkeypatch, tmp_path, species=[("Genus species", "Test Bird")])
    folder = env["clips"] / "Genus_species"
    folder.mkdir(parents=True)
    (folder / "_REFERENCE_Genus_species_XC9_1.mp3").write_bytes(b"old")
    mod.references.write_sidecar(folder, {
        "common_name": "Test Bird", "scientific_name": "Genus species",
        "source": "XC", "type": "call", "region": "Australia",
        "record": "https://xeno-canto.org/9", "license": CC,
        "attribution": "Prior Recordist (Xeno-canto XC9), CC-BY-NC-SA",
        "file": "_REFERENCE_Genus_species_XC9_1.mp3", "n_clips": "1"})

    def _never(*a, **k):
        raise AssertionError("an existing reference must not be re-fetched")

    monkeypatch.setattr(mod, "find_references", _never)

    mod.main()

    out = capsys.readouterr().out
    assert "(reference exists)" in out
    assert "downloaded 0, missing 0" in out
    manifest = _read_csv(env["reports"] / "reference_sources.csv")
    assert [r["scientific_name"] for r in manifest] == ["Genus species"]
    assert manifest[0]["file"] == "_REFERENCE_Genus_species_XC9_1.mp3"


def test_missing_and_error_both_count_as_missing(tmp_path, monkeypatch, capsys):
    """A species with no reference found and one whose lookup raises both count as missing."""
    env = _wire(mod, monkeypatch, tmp_path,
                species=[("Genus species", "Test Bird"),
                         ("Alia alia", "Other Bird")])

    def _find(name, *a, **k):
        if name == "Alia alia":
            raise RuntimeError("source unreachable")
        return []

    monkeypatch.setattr(mod, "find_references", _find)

    mod.main()

    out = capsys.readouterr().out
    assert "downloaded 0, missing 2" in out
    assert "no reference audio found" in out
    assert "ERROR: source unreachable" in out
    assert not list(env["clips"].rglob("_REFERENCE_*")), "no clip may land"


def test_refused_clip_is_not_credited(tmp_path, monkeypatch, capsys):
    """A clip the audio check refuses gets no credits file and is logged with its verdict."""
    env = _wire(mod, monkeypatch, tmp_path, species=[("Genus species", "Test Bird")])
    monkeypatch.setattr(mod, "find_references", lambda *a, **k: [_candidate("1")])

    def _refuse(path, **kwargs):
        return audio_validate.CheckResult(
            clip_id=str(kwargs.get("clip_id", "")),
            source=str(kwargs.get("source", "")),
            scientific_name=str(kwargs.get("scientific_name", "")),
            profile=str(kwargs.get("profile", "")),
            path=Path(path), original_name=Path(path).name,
            verdict=audio_validate.SILENT, accepted=False,
            note="peak below the silence floor")

    monkeypatch.setattr(mod.audio_validate, "validate_saved_audio", _refuse)

    mod.main()

    out = capsys.readouterr().out
    assert "REFUSED" in out and "no reference audio downloaded" in out
    assert "downloaded 0, missing 1" in out
    assert "audio check: 1 clip(s) checked" in out
    folder = env["clips"] / "Genus_species"
    assert not (folder / "_REFERENCE_credits.csv").exists()
    log = _read_csv(env["reports"] / audio_validate.CHECK_LOG_NAME)
    assert len(log) == 1 and log[0]["verdict"] == audio_validate.SILENT


def test_skip_covered_counts_the_covered_species(tmp_path, monkeypatch, capsys):
    """With --skip-covered, a species a higher-priority profile holds a reference for is
    counted and gets no folder."""
    _wire(mod, monkeypatch, tmp_path,
          species=[("Genus species", "Test Bird"), ("Alia alia", "Other Bird")],
          argv=["step06_reference_calls.py", "--profile", "perch", "--skip-covered"])
    held = tmp_path / "clips" / "birds" / "Alia_alia"
    held.mkdir()
    (held / "_REFERENCE_Alia_alia_XC9_1.mp3").write_bytes(b"old")
    monkeypatch.setattr(mod, "find_references", lambda *a, **k: [_candidate("1")])

    mod.main()

    out = capsys.readouterr().out
    assert "downloaded 1, missing 0" in out
    assert "skipped 1 already covered by a higher-priority profile" in out
    perch = tmp_path / "clips" / "perch"
    assert (perch / "Genus_species").is_dir()
    assert not (perch / "Alia_alia").exists(), \
        "a covered species must not even get a folder"


def test_a_lower_priority_profile_does_not_cover_a_species(tmp_path, monkeypatch):
    _wire(mod, monkeypatch, tmp_path, species=[("Alia alia", "Other Bird")])
    held = tmp_path / "clips" / "perch" / "Alia_alia"
    held.mkdir()
    (held / "_REFERENCE_Alia_alia_XC9_1.mp3").write_bytes(b"old")
    assert mod.covered_elsewhere("Alia alia", "birds", {}) is None
    assert mod.covered_elsewhere("Alia alia", "perch", {}) is None


# ================================================ fetch_species() and main()'s tally

def test_fetch_species_returns_one_record(tmp_path, monkeypatch):
    """fetch_species() returns a fetched SpeciesResult with its manifest row and one audio check."""
    env = _wire(mod, monkeypatch, tmp_path, species=[("Genus species", "Test Bird")])
    monkeypatch.setattr(mod, "find_references", lambda *a, **k: [_candidate("1")])

    clips_root = env["clips"]
    reports = env["reports"]
    ctx = mod.RunContext(
        profile="birds", clips_root=clips_root, force=False, clips=3, audition=0,
        skip_covered=False, aliases={}, rejects=set(), pins={}, species_class={},
        pick_detector=lambda sci: None,
        check_log=reports / audio_validate.CHECK_LOG_NAME,
        quarantine=tmp_path / "quarantine" / "birds",
        raw_dir=reports / "reference-raw",
        audition_log=reports / "reference_audition_scores.csv")

    res = mod.fetch_species(ctx, "Genus species", "Test Bird")

    assert res.status == "fetched"
    assert res.scientific_name == "Genus species" and res.common_name == "Test Bird"
    assert res.row is not None
    assert res.row["file"] == "_REFERENCE_Genus_species_XC1_1.mp3"
    assert (clips_root / "Genus_species" / res.row["file"]).exists()
    assert len(res.checks) == 1
    assert res.auditioned == 0


def test_main_tallies_from_fetch_species(tmp_path, monkeypatch, capsys):
    """main() tallies each SpeciesResult status, counting error with missing. The manifest
    holds the fetched row and the existing species' row."""
    species = [("Aa aa", "Fetched Bird"), ("Bb bb", "Existing Bird"),
               ("Cc cc", "Covered Bird"), ("Dd dd", "Absent Bird"),
               ("Ee ee", "Broken Bird")]
    env = _wire(mod, monkeypatch, tmp_path, species=species)

    # Bb bb's existing clip and sidecar, which write_manifest() rebuilds its manifest row from.
    kept = env["clips"] / "Bb_bb"
    kept.mkdir(parents=True)
    (kept / "_REFERENCE_Bb_bb_XC9_1.mp3").write_bytes(b"old")
    mod.references.write_sidecar(kept, {
        "common_name": "Existing Bird", "scientific_name": "Bb bb", "source": "XC",
        "type": "call", "region": "Australia", "record": "", "license": CC,
        "attribution": "Prior Recordist (Xeno-canto XC9), CC-BY-NC-SA",
        "file": "_REFERENCE_Bb_bb_XC9_1.mp3", "n_clips": "1"})

    fetched_row = {"common_name": "Fetched Bird", "scientific_name": "Aa aa",
                   "source": "XC", "type": "call", "region": "Australia",
                   "record": "https://xeno-canto.org/1", "license": CC,
                   "attribution": "A Recordist (Xeno-canto XC1), CC-BY-NC-SA",
                   "file": "_REFERENCE_Aa_aa_XC1_1.mp3", "n_clips": "1"}
    scripted = {
        "Aa aa": mod.SpeciesResult("Aa aa", "Fetched Bird", "fetched",
                                   row=fetched_row),
        "Bb bb": mod.SpeciesResult("Bb bb", "Existing Bird", "exists"),
        "Cc cc": mod.SpeciesResult("Cc cc", "Covered Bird", "covered"),
        "Dd dd": mod.SpeciesResult("Dd dd", "Absent Bird", "missing"),
        "Ee ee": mod.SpeciesResult("Ee ee", "Broken Bird", "error"),
    }
    monkeypatch.setattr(mod, "fetch_species",
                        lambda ctx, scientific_name, common_name: scripted[scientific_name])

    mod.main()

    out = capsys.readouterr().out
    assert "downloaded 1, missing 2" in out
    assert "skipped 1 already covered by a higher-priority profile" in out
    manifest = _read_csv(env["reports"] / "reference_sources.csv")
    by_sci = {r["scientific_name"]: r for r in manifest}
    assert set(by_sci) == {"Aa aa", "Bb bb"}, "the fetched row and the existing reference's row"
    assert by_sci["Aa aa"]["file"] == "_REFERENCE_Aa_aa_XC1_1.mp3"
    assert by_sci["Bb bb"]["file"] == "_REFERENCE_Bb_bb_XC9_1.mp3"


def test_fetch_species_prints_the_traceback_of_an_unexpected_error(tmp_path, monkeypatch,
                                                                    capsys):
    """An error inside the fetch is tallied as "error" with its traceback on stderr."""
    env = _wire(mod, monkeypatch, tmp_path, species=[("Genus species", "Test Bird")])

    def broken(*a, **k):
        raise RuntimeError("provider exploded")
    monkeypatch.setattr(mod, "find_references", broken)
    ctx = mod.RunContext(
        profile="birds", clips_root=env["clips"], force=False, clips=3, audition=0,
        skip_covered=False, aliases={}, rejects=set(), pins={}, species_class={},
        pick_detector=lambda sci: None,
        check_log=env["reports"] / audio_validate.CHECK_LOG_NAME,
        quarantine=tmp_path / "quarantine" / "birds",
        raw_dir=env["reports"] / "reference-raw",
        audition_log=env["reports"] / "reference_audition_scores.csv")

    res = mod.fetch_species(ctx, "Genus species", "Test Bird")

    captured = capsys.readouterr()
    assert res.status == "error"
    assert "ERROR: provider exploded" in captured.out
    assert "Traceback" in captured.err and "RuntimeError: provider exploded" in captured.err


# ================================================ G2–G7: fetch_species and find_references

def _ctx(mod, env, tmp_path, **over):
    kw = dict(profile="birds", clips_root=env["clips"], force=False, clips=3, audition=0,
              skip_covered=False, aliases={}, rejects=set(), pins={}, species_class={},
              pick_detector=lambda sci: None,
              check_log=env["reports"] / audio_validate.CHECK_LOG_NAME,
              quarantine=tmp_path / "quarantine" / "birds",
              raw_dir=env["reports"] / "reference-raw",
              audition_log=env["reports"] / "reference_audition_scores.csv")
    kw.update(over)
    return mod.RunContext(**kw)


def test_a_sidecar_only_folder_is_not_an_existing_reference(tmp_path, monkeypatch):
    env = _wire(mod, monkeypatch, tmp_path, species=[("Genus species", "Test Bird")])
    folder = env["clips"] / "Genus_species"
    folder.mkdir(parents=True)
    (folder / "_REFERENCE_source.txt").write_text("stale sidecar\n")
    monkeypatch.setattr(mod, "find_references", lambda *a, **k: [_candidate("1")])
    res = mod.fetch_species(_ctx(mod, env, tmp_path), "Genus species", "Test Bird")
    assert res.status == "fetched"


def test_force_keeps_the_old_clips_when_every_download_fails(tmp_path, monkeypatch):
    env = _wire(mod, monkeypatch, tmp_path, species=[("Genus species", "Test Bird")])
    folder = env["clips"] / "Genus_species"
    folder.mkdir(parents=True)
    old = folder / "_REFERENCE_Genus_species_XC9_1.mp3"
    old.write_bytes(b"old")
    (folder / "_REFERENCE_source.txt").write_text("old sidecar\n")
    monkeypatch.setattr(mod, "find_references", lambda *a, **k: [_candidate("1")])

    def fail(url, dest, **kwargs):
        raise OSError("network down")
    monkeypatch.setattr(mod.netfetch, "download_file", fail)
    res = mod.fetch_species(_ctx(mod, env, tmp_path, force=True), "Genus species", "Test Bird")
    assert res.status == "missing"
    assert old.read_bytes() == b"old" and (folder / "_REFERENCE_source.txt").exists()


def test_force_replaces_the_old_clips_once_a_new_one_is_saved(tmp_path, monkeypatch):
    env = _wire(mod, monkeypatch, tmp_path, species=[("Genus species", "Test Bird")])
    folder = env["clips"] / "Genus_species"
    folder.mkdir(parents=True)
    old = folder / "_REFERENCE_Genus_species_XC9_1.mp3"
    old.write_bytes(b"old")
    monkeypatch.setattr(mod, "find_references", lambda *a, **k: [_candidate("1")])
    res = mod.fetch_species(_ctx(mod, env, tmp_path, force=True), "Genus species", "Test Bird")
    assert res.status == "fetched"
    assert not old.exists()
    assert (folder / "_REFERENCE_Genus_species_XC1_1.mp3").exists()


def test_the_sidecar_credit_is_the_first_saved_clips_not_the_first_candidates(
        tmp_path, monkeypatch):
    env = _wire(mod, monkeypatch, tmp_path, species=[("Genus species", "Test Bird")])
    monkeypatch.setattr(mod, "find_references",
                        lambda *a, **k: [_candidate("1"), _candidate("2")])

    def download(url, dest, **kwargs):
        if url.endswith("XC1.mp3"):
            raise OSError("first candidate gone")
        Path(dest).write_bytes(b"ID3fake")
    monkeypatch.setattr(mod.netfetch, "download_file", download)
    res = mod.fetch_species(_ctx(mod, env, tmp_path), "Genus species", "Test Bird")
    assert res.status == "fetched" and res.row is not None
    assert res.row["file"] == "_REFERENCE_Genus_species_XC2_2.mp3"
    assert res.row["record"] == "https://xeno-canto.org/2"
    assert "XC2" in res.row["attribution"]


def test_inat_is_tried_when_the_gbif_candidate_is_rejected(monkeypatch):
    monkeypatch.setattr(mod.config, "XENO_CANTO_API_KEY", "")
    monkeypatch.setattr(mod, "xeno_canto_reference", lambda scientific_name, **k: _candidate("7"))
    monkeypatch.setattr(mod, "inat_reference",
                        lambda scientific_name, **k: _candidate("55", source="iNat"))
    out = mod.find_references("Genus species", rejects={("XC", "7")})
    assert [c["id"] for c in out] == ["55"]


def test_an_inat_failure_is_a_miss_not_an_error(monkeypatch, capsys):
    monkeypatch.setattr(mod.config, "XENO_CANTO_API_KEY", "")
    monkeypatch.setattr(mod, "xeno_canto_reference", lambda scientific_name, **k: None)

    def boom(scientific_name, **k):
        raise OSError("inat down")
    monkeypatch.setattr(mod, "inat_reference", boom)
    assert mod.find_references("Genus species") == []
    assert "inaturalist lookup failed" in capsys.readouterr().out.lower()


def test_gbif_ranking_reads_a_qualified_call_type_as_a_call(monkeypatch):
    """GBIF's behavior field is free text: "flight call" ranks with "call", above "song"."""
    def occ(beh, ident):
        return {"behavior": beh, "references": f"https://xeno-canto.org/XC{ident}",
                "media": [{"type": "Sound", "identifier": f"https://x/{ident}.mp3",
                           "license": CC, "creator": "R"}]}
    pages = {"gbif-match": {"usageKey": 1},
             "gbif-occurrence-au": {"results": [occ("song", 1), occ("flight call", 2)]}}
    monkeypatch.setattr(mod.config, "COUNTRY_CODE", "AU")
    monkeypatch.setattr(mod, "_fetch_raw", lambda url, raw_dir, sci, tag: pages.get(tag, {}))
    best = mod.xeno_canto_reference("Genus species")
    assert best is not None and best["id"] == "2"


def test_gbif_searches_worldwide_only_without_a_country(monkeypatch):
    """With no COUNTRY_CODE the GBIF search runs worldwide only."""
    monkeypatch.setattr(mod.config, "COUNTRY_CODE", "")
    tags = []

    def fetch(url, raw_dir, sci, tag):
        tags.append(tag)
        if tag == "gbif-match":
            return {"usageKey": 1}
        assert "&country=" not in url
        return {"results": [{"behavior": "call", "references": "https://xeno-canto.org/XC3",
                             "media": [{"type": "Sound", "identifier": "https://x/3.mp3",
                                        "license": CC, "creator": "R"}]}]}
    monkeypatch.setattr(mod, "_fetch_raw", fetch)
    best = mod.xeno_canto_reference("Genus species")
    assert tags == ["gbif-match", "gbif-occurrence-global"]
    assert best is not None and best["region"] == "global"


def test_gbif_scopes_to_the_configured_country_first(monkeypatch):
    monkeypatch.setattr(mod.config, "COUNTRY_CODE", "NZ")
    urls = []

    def fetch(url, raw_dir, sci, tag):
        urls.append(url)
        if tag == "gbif-match":
            return {"usageKey": 1}
        return {"results": [{"behavior": "call", "references": "https://xeno-canto.org/XC3",
                             "media": [{"type": "Sound", "identifier": "https://x/3.mp3",
                                        "license": CC, "creator": "R"}]}]}
    monkeypatch.setattr(mod, "_fetch_raw", fetch)
    best = mod.xeno_canto_reference("Genus species")
    assert urls[1].endswith("&country=NZ")
    assert best is not None and best["region"] == "NZ"
