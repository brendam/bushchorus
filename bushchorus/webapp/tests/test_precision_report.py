"""precision_report.py: the per-pair table, its CSV and the owner's route."""
from __future__ import annotations

import csv
import io

import pytest
from fastapi.testclient import TestClient

from webapp import db, order, precision_report, reviews, settings
from webapp.tests._helpers import LOC_1, LOC_2

from .conftest import make_store

config = settings.config

MAGPIE = "Gymnorhina tibicen"
WREN = "Malurus cyaneus"
_ROWS = {
    "perch": [(LOC_1, "f1.WAV", 10.0, 15.0), (LOC_1, "f1.WAV", 20.0, 25.0),
              (LOC_2, "f2.WAV", 30.0, 35.0)],
    "birds": [(LOC_1, "f1.WAV", 11.0, 14.0), (LOC_2, "f3.WAV", 50.0, 53.0)],
    "frogs": [],
}


@pytest.fixture
def stores(tmp_path, monkeypatch, review_dir, neutral_deployments):
    paths = {}
    for prof, rows in _ROWS.items():
        p = tmp_path / f"{prof}.sqlite"
        store_rows = [{"location": dep.split("/")[1], "deployment_id": dep, "file": f,
                       "start_s": s, "end_s": e, "scientific_name": MAGPIE,
                       "common_name": "Australian Magpie"} for (dep, f, s, e) in rows]
        if prof == "birds":
            store_rows.append({"deployment_id": LOC_2, "file": "f9.WAV", "start_s": 5.0,
                               "end_s": 8.0, "scientific_name": WREN,
                               "common_name": "Superb Fairywren"})
        make_store(p, store_rows)
        paths[prof] = p
    monkeypatch.setattr(config, "db_path",
                        lambda profile: paths.get(profile, tmp_path / f"no-{profile}.sqlite"))
    cls_csv = tmp_path / "species_class.csv"
    cls_csv.write_text(f"scientific_name,class\n{MAGPIE},bird\n{WREN},bird\n")
    monkeypatch.setattr(config, "species_class_path", lambda: cls_csv)
    monkeypatch.setattr(config, "REPORTS", tmp_path / "reports")
    db._species_class.cache_clear()
    order._class_frame_cached.cache_clear()
    reviews.init_db()
    yield paths
    db._species_class.cache_clear()
    order._class_frame_cached.cache_clear()


def _save(det, dep, file, start_s, verdict):
    reviews.set_verdict(profile=det, deployment_id=dep, file=file, start_s=start_s,
                        scientific_name=MAGPIE, common_name="Australian Magpie",
                        confidence=0.9, verdict=verdict)


def test_rows_carry_the_estimate_the_strata_and_the_agreement(stores):
    for dep, f, s, _e in _ROWS["perch"]:
        _save("perch", dep, f, s, "accept" if dep == LOC_1 else "reject")
    reviews.record_relisten(profile="perch", deployment_id=LOC_1, file="f1.WAV",
                            start_s=10.0, scientific_name=MAGPIE, verdict="reject")
    table = precision_report.rows("bird")
    assert [(r["detector"], r["scientific_name"]) for r in table] == [
        ("perch", MAGPIE), ("birds", MAGPIE), ("birds", WREN)]
    perch = table[0]
    assert perch["detections"] == 3 and perch["verified"] == 3 and perch["finished"]
    # record_relisten() writes the blind reject to the first clip's review row.
    assert perch["precision"] == pytest.approx(1 / 3, abs=1e-4)      # rounded to 4 places
    assert perch["ci_low"] == perch["ci_high"] == perch["precision"]      # a census
    assert perch["co_verified"] == 1 and perch["co_rate"] == 0.0    # f1@10 meets birds f1@11
    assert perch["alone_verified"] == 2 and perch["alone_rate"] == 0.5
    assert perch["relisten_own_total"] == 1 and perch["relisten_own_agree"] == 0
    assert perch["common_name"] == "Australian Magpie"
    wren = table[2]
    assert wren["precision"] is None and wren["stage"] == "census" and wren["more_needed"] == 1


def test_csv_has_every_column_and_blanks_for_none(stores):
    text = precision_report.to_csv(precision_report.rows("bird"))
    got = list(csv.DictReader(io.StringIO(text)))
    assert tuple(got[0].keys()) == precision_report.COLUMNS
    assert got[0]["precision"] == "" and got[0]["finished"] == "False"


def test_main_writes_one_csv_per_class_and_the_agreement_table(stores, capsys):
    _save("perch", LOC_1, "f1.WAV", 10.0, "accept")
    reviews.record_relisten(profile="perch", deployment_id=LOC_1, file="f1.WAV",
                            start_s=10.0, scientific_name=MAGPIE, verdict="accept")
    assert precision_report.main([]) == 0
    out = capsys.readouterr().out.strip().splitlines()
    assert out == [str(config.REPORTS / "precision-bird.csv"),
                   str(config.REPORTS / "relisten-agreement.csv")]
    assert (config.REPORTS / "precision-bird.csv").read_text().startswith("class,detector,")
    got = list(csv.DictReader(io.StringIO(
        (config.REPORTS / "relisten-agreement.csv").read_text())))
    assert tuple(got[0].keys()) == precision_report.AGREEMENT_COLUMNS
    assert got == [{"reviewer_id": reviews.current_reviewer().reviewer_id,
                    "month": reviews._now()[:7], "kind": "own", "agree": "1", "total": "1"}]


def test_the_owner_fetches_the_table_as_csv(stores):
    from webapp.app import app
    with TestClient(app) as client:
        r = client.get("/api/precision.csv?cls=bird&scope=all")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/csv")
    assert "attachment" in r.headers["content-disposition"]
    assert r.text.splitlines()[0].startswith("class,detector,scientific_name")
    assert f"bird,perch,{MAGPIE}" in r.text


def test_rows_carry_the_corrected_count_with_its_range(stores):
    for dep, f, s, _e in _ROWS["perch"]:
        _save("perch", dep, f, s, "accept" if dep == LOC_1 else "reject")
    table = precision_report.rows("bird")
    perch = table[0]
    assert perch["correct_hits"] == perch["correct_low"] == perch["correct_high"] == 2.0
    assert table[2]["correct_hits"] is None
    for col in ("correct_hits", "correct_low", "correct_high"):
        assert col in precision_report.COLUMNS
