"""Tests for the audition score log, audition_scores.csv."""
from __future__ import annotations

import csv
from pathlib import Path

import reference_audition
import reference_scoring

SCI = "Genus species"
FROG_MODEL = "/models/VicFrogNET.tflite"


def _cand(cid, url="https://xeno-canto.org/x/download.mp3"):
    return {"id": cid, "source": "XC", "audio_url": url, "type": "call", "q": "A",
            "length_s": 5, "also": [], "playback": "no", "recordist": f"R{cid}",
            "license": "cc-by", "in_country": True}


def _fake_pool(monkeypatch, *, fail: frozenset[str] | set[str] = frozenset()):
    """Stub the network: `download_file` writes a tiny file unless the id is in *fail*."""
    def fake_download(url, dest, **kw):
        cid = Path(dest).stem.replace("XC", "")
        if cid in fail:
            raise netfetch_error(f"HTTP 404 for {cid}")
        Path(dest).parent.mkdir(parents=True, exist_ok=True)
        Path(dest).write_bytes(b"not really audio")

    netfetch_error = reference_audition.netfetch.DownloadError
    monkeypatch.setattr(reference_audition.netfetch, "download_file", fake_download)


def _fake_scores(monkeypatch, per_detector: dict):
    """Stub score_targets with one detection per candidate at the confidence *per_detector*
    lists for it under the detector's label. A candidate not listed has no detections."""
    def fake(files, classifier):
        label = reference_scoring.detector_label(classifier)
        table = per_detector.get(label, {})
        out = {}
        for path, sci in files:
            cid = Path(path).stem.replace("XC", "")
            conf = table.get(cid)
            out[path] = ([(0.0, 3.0, conf, sci)] if conf is not None else [])
        return out

    monkeypatch.setattr(reference_audition.reference_scoring, "score_targets", fake)


def _rows(path: Path) -> list[dict]:
    with path.open(newline="") as fh:
        return list(csv.DictReader(fh))


def test_one_row_per_candidate_per_detector(monkeypatch, tmp_path):
    _fake_pool(monkeypatch)
    _fake_scores(monkeypatch, {"BirdNET": {"a": 0.90, "b": 0.10},
                               "VicFrogNET": {"a": 0.05, "b": 0.02}})
    log = tmp_path / "audition_scores.csv"
    reference_audition.audition(tmp_path / "pool", SCI, [_cand("a"), _cand("b")], want=1,
                   classifiers=[None, FROG_MODEL],
                   scores_log=log, profile="birds", search_name=SCI)
    rows = _rows(log)
    assert len(rows) == 4
    assert {(r["id"], r["detector"]) for r in rows} == {
        ("a", "BirdNET"), ("a", "VicFrogNET"),
        ("b", "BirdNET"), ("b", "VicFrogNET")}
    a_birdnet = next(r for r in rows if r["id"] == "a" and r["detector"] == "BirdNET")
    # Each row holds its own detector's best score for the candidate.
    assert float(a_birdnet["score"]) == 0.90
    a_frog = next(r for r in rows if r["id"] == "a" and r["detector"] == "VicFrogNET")
    assert float(a_frog["score"]) == 0.05
    assert a_frog["heard"] == "yes"        # heard uses the best score across detectors
    assert a_birdnet["profile"] == "birds"
    assert a_birdnet["scientific_name"] == SCI
    assert a_birdnet["source"] == "XC"
    assert a_birdnet["download"] == "ok"
    assert a_birdnet["fetched_at"]


def test_rank_is_the_position_in_the_metadata_ranked_pool(monkeypatch, tmp_path):
    _fake_pool(monkeypatch)
    _fake_scores(monkeypatch, {"BirdNET": {"a": 0.9, "b": 0.9, "c": 0.9}})
    log = tmp_path / "audition_scores.csv"
    reference_audition.audition(tmp_path / "pool", SCI,
                   [_cand("a"), _cand("b"), _cand("c")], want=1, classifiers=[None],
                   scores_log=log, profile="birds", search_name=SCI)
    assert {r["id"]: r["rank"] for r in _rows(log)} == {"a": "1", "b": "2", "c": "3"}


def test_a_failed_download_still_gets_a_row(monkeypatch, tmp_path):
    """A candidate whose download failed gets one row, with the error in download and score
    left empty."""
    _fake_pool(monkeypatch, fail={"b"})
    _fake_scores(monkeypatch, {"BirdNET": {"a": 0.9}})
    log = tmp_path / "audition_scores.csv"
    reference_audition.audition(tmp_path / "pool", SCI, [_cand("a"), _cand("b")], want=2,
                   classifiers=[None], scores_log=log, profile="birds", search_name=SCI)
    rows = _rows(log)
    b = [r for r in rows if r["id"] == "b"]
    assert len(b) == 1
    assert b[0]["score"] == ""
    assert b[0]["heard"] == "no"
    assert b[0]["chosen"] == "no"
    assert b[0]["download"] and b[0]["download"] != "ok"
    assert "404" in b[0]["download"]


def test_chosen_matches_what_audition_returned(monkeypatch, tmp_path):
    _fake_pool(monkeypatch)
    _fake_scores(monkeypatch, {"BirdNET": {"a": 0.01, "b": 0.99}})
    log = tmp_path / "audition_scores.csv"
    chosen = reference_audition.audition(tmp_path / "pool", SCI, [_cand("a"), _cand("b")], want=1,
                            classifiers=[None], scores_log=log, profile="birds",
                            search_name=SCI)
    chosen_ids = {c["id"] for c in chosen}
    assert chosen_ids == {"b"}
    flags = {r["id"]: r["chosen"] for r in _rows(log)}
    assert flags == {"a": "no", "b": "yes"}


def test_floor_and_heard_follow_the_classifier_set(monkeypatch, tmp_path):
    """With Perch the only detector, each row records PERCH_AUDITION_MIN_CONF as its floor
    and judges heard against it."""
    _fake_pool(monkeypatch)
    _fake_scores(monkeypatch, {"Perch": {"a": 0.99}})
    log = tmp_path / "audition_scores.csv"
    reference_audition.audition(tmp_path / "pool", SCI, [_cand("a")], want=1,
                   classifiers=[reference_scoring.PERCH], scores_log=log,
                   profile="perch", search_name=SCI)
    row = _rows(log)[0]
    assert row["detector"] == "Perch"
    assert float(row["floor"]) == reference_audition.PERCH_AUDITION_MIN_CONF
    assert row["heard"] == "no"


def test_pinned_is_recorded(monkeypatch, tmp_path):
    _fake_pool(monkeypatch)
    _fake_scores(monkeypatch, {"BirdNET": {"a": 0.001, "b": 0.99}})
    log = tmp_path / "audition_scores.csv"
    reference_audition.audition(tmp_path / "pool", SCI, [_cand("a"), _cand("b")], want=1,
                   classifiers=[None], pins=[("XC", "a")], scores_log=log,
                   profile="birds", search_name=SCI)
    rows = {r["id"]: r for r in _rows(log)}
    assert rows["a"]["pinned"] == "yes"
    assert rows["a"]["chosen"] == "yes"        # a pin outranks the detector
    assert rows["b"]["pinned"] == "no"


def test_the_log_is_append_only_across_runs(monkeypatch, tmp_path):
    _fake_pool(monkeypatch)
    _fake_scores(monkeypatch, {"BirdNET": {"a": 0.9}})
    log = tmp_path / "audition_scores.csv"
    for _ in range(2):
        reference_audition.audition(tmp_path / "pool", SCI, [_cand("a")], want=1,
                                    classifiers=[None],
                       scores_log=log, profile="birds", search_name=SCI)
    assert len(_rows(log)) == 2                                  # rows accumulate
    assert log.read_text().count("fetched_at,profile") == 1      # header written once


def test_no_log_path_writes_nothing(monkeypatch, tmp_path):
    _fake_pool(monkeypatch)
    _fake_scores(monkeypatch, {"BirdNET": {"a": 0.9}})
    out = reference_audition.audition(tmp_path / "pool", SCI, [_cand("a")], want=1,
                                      classifiers=[None])
    assert [c["id"] for c in out] == ["a"]                        # unchanged behaviour
    assert not list(tmp_path.glob("*.csv"))
