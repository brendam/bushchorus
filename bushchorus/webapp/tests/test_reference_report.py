"""Tests for reporting a reference clip and marking a report handled."""
from __future__ import annotations

import sqlite3

from webapp import reviews, settings

from .test_identity import access, sam  # noqa: F401  (fixtures)
from .test_reference_popup import SCI, _refs

REASONS = settings.REFERENCE_REPORT_REASONS


def test_every_reason_has_a_label():
    assert REASONS and all(key and label for key, label in REASONS.items())


def test_fresh_store_has_the_reference_report_table(review_dir):
    reviews.init_db()
    con = sqlite3.connect(review_dir / "reviews.sqlite")
    cols = [r[1] for r in con.execute("PRAGMA table_info(reference_report)")]
    assert con.execute("PRAGMA user_version").fetchone()[0] == reviews.SCHEMA_VERSION
    for c in ("scientific_name", "asset_profile", "clip_file", "clip_index", "reasons",
              "comment", "reporter_id", "created_at", "handled_at", "handled_by"):
        assert c in cols, cols
    con.close()


def _report(client, headers=None, **over):
    body = {"profile": "birds", "common_name": "Buff-rumped Thornbill",
            "clip_index": 1, "reasons": ["noise", "too-short"],
            "comment": "mostly traffic; the bird is 1 s at the end"}
    body.update(over)
    return client.post("/api/reference/report", json=body, headers=headers or {})


def test_report_names_the_species_and_the_clip_file(client, tmp_path, monkeypatch):
    _refs(tmp_path, monkeypatch)
    r = _report(client)
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["scientific_name"] == SCI
    assert j["clip_file"] == "_REFERENCE_b_2.mp3"      # index 1 of the served list
    assert j["clip_index"] == 1
    assert j["reasons"] == ["noise", "too-short"]
    assert j["reporter_id"] == settings.REVIEWER_ID
    assert j["handled_at"] is None
    # a report writes no review row
    con = sqlite3.connect(reviews.settings.REVIEWS_DB)
    assert con.execute("SELECT COUNT(*) FROM review").fetchone()[0] == 0
    assert con.execute("SELECT COUNT(*) FROM review_history").fetchone()[0] == 0
    assert con.execute("SELECT COUNT(*) FROM reference_report").fetchone()[0] == 1
    con.close()


def test_report_validation(client, tmp_path, monkeypatch):
    _refs(tmp_path, monkeypatch)
    assert _report(client, reasons=["bogus"]).status_code == 400
    assert _report(client, reasons=[], comment="").status_code == 400  # no reason and no comment
    # a comment alone is fine
    assert _report(client, reasons=[], comment="just a note").status_code == 200
    assert _report(client, clip_index=7).status_code == 400  # past the last clip
    assert _report(client, common_name="No Such Bird").status_code == 404


def test_reports_list_on_storage_and_owner_marks_handled(client, tmp_path, monkeypatch,
                                                         access, sam):  # noqa: F811
    _refs(tmp_path, monkeypatch)
    rid = _report(client, headers=sam, reasons=["mimicry"], comment="lyrebird bit").json()["id"]
    assert reviews.reference_reports()[0]["reporter_id"] == "sam"
    html = client.get("/deployments?cls=bird").text  # the owner's view (no Access header)
    assert "Reference clip reports" in html
    assert "_REFERENCE_b_2.mp3" in html and "lyrebird bit" in html and "Mimicry" in html
    created = reviews.reference_reports()[0]["created_at"]
    assert created.endswith("+00:00")
    assert (f'<time class="utc" datetime="{created}">'
            f'{created[:16].replace("T", " ")} UTC</time>') in html
    # only the deployment's own reviewer (REVIEWER_ID) can mark a report handled
    assert client.post(f"/api/reference/report/{rid}/handle", headers=sam).status_code == 403
    r = client.post(f"/api/reference/report/{rid}/handle")
    assert r.status_code == 200 and r.json()["handled_by"] == settings.REVIEWER_ID
    assert reviews.reference_reports() == []
    assert reviews.reference_reports(open_only=False)[0]["handled_at"]
    assert "lyrebird bit" not in client.get("/deployments?cls=bird").text
    assert client.post("/api/reference/report/999/handle").status_code == 404


def test_species_page_carries_the_report_link_and_reasons(client, tmp_path, monkeypatch):
    _refs(tmp_path, monkeypatch)
    html = client.get("/species/Buff-rumped%20Thornbill?cls=bird&scope=all").text
    assert 'class="ref-report"' in html
    assert "window.REF_REPORT_REASONS" in html and '"not-our-call"' in html


def test_help_page_points_at_the_report_link_not_a_remark(client):
    html = client.get("/how-to-review?cls=bird").text
    assert "say so in a remark" not in html
    assert "report" in html.lower() and "reference" in html.lower()


def test_report_links_the_species_by_its_url_name_and_class(client):
    reviews.add_reference_report(
        scientific_name="Malurus cyaneus", asset_profile="birds",
        clip_file="_REFERENCE_a_1.mp3", clip_index=0, reasons=["noise"], comment=None)
    html = client.get("/deployments?cls=frog").text
    href = "/species/Superb%20Fairywren?cls=bird&scope=all"
    assert f'<a href="{href}" title="Malurus cyaneus">Superb Fairy-wren</a>' in html
    assert client.get(href, follow_redirects=False).status_code == 200
