"""Tests for the app's help text: tooltips and the How to review and About pages."""
from __future__ import annotations

import re

import jinja2

from webapp import reviews, settings
from webapp.tests.test_identity import access, sam  # noqa: F401  (fixtures)

THORNBILL = "Buff-rumped%20Thornbill"
PAGE = f"/species/{THORNBILL}?cls=bird&scope=all"


def test_verdict_help_covers_every_verdict_with_one_sentence_each():
    assert set(reviews.VERDICT_HELP) == set(reviews.VERDICTS)
    for v, text in reviews.VERDICT_HELP.items():
        assert text and text[0].isupper() and text.rstrip().endswith("."), (v, text)


def test_every_verdict_button_carries_the_shared_definition(client):
    html = client.get(f"{PAGE}&mode=all&n=5").text
    for v in reviews.VERDICTS:
        m = re.search(rf'<button class="verdict v-{v}[^"]*" data-verdict="{v}"[^>]*'
                      r'title="([^"]+)"', html)
        assert m, v
        assert m.group(1) == reviews.VERDICT_HELP[v]
    # the add-species entry line uses the same words for its three buttons
    for v in ("accept", "likely", "uncertain"):
        assert (f'class="verdict v-{v}" data-verdict="{v}" '
                f'title="{reviews.VERDICT_HELP[v]}"') in html


def test_bare_controls_carry_tooltips(client):
    html = client.get(f"{PAGE}&mode=all&n=5").text
    assert re.search(r'<a class="rulebtn[^"]*"[^>]*title="[^"]*ranked[^"]*"[^>]*>Top ', html)
    assert re.search(r'<a class="rulebtn[^"]*"[^>]*title="[^"]*ranked[^"]*"[^>]*>Lowest ', html)
    assert re.search(
        r'<a class="rulebtn[^"]*"[^>]*title="[^"]*preset random order[^"]*"[^>]*>Random', html)
    assert re.search(r'<a class="rulebtn[^"]*"[^>]*title="[^"]+"[^>]*>All<', html)
    for cls in ("ann-select", "remarks", "addsp-toggle"):
        assert re.search(rf'class="{cls}"[^>]*title="[^"]+"', html), cls
    assert re.search(r'<select name="n"[^>]*title="[^"]+"', html)
    assert re.search(r'<select name="status"[^>]*title="[^"]+"', html)
    assert re.search(r'<span class="conf" title="[^"]+"', html)


def test_index_verdict_columns_carry_the_verdict_name(client):
    index = client.get("/?cls=bird&scope=all").text
    for symbol, name in (("✓", "accept"), ("≈", "likely"), ("?", "uncertain"), ("✗", "reject")):
        assert re.search(
            rf'sort={name}"[^>]*title="{name}[^"]*" aria-label="{name}">{re.escape(symbol)}</a>',
            index), name
    assert re.search(r'sort=not-reviewed"[^>]*title="[^"]+">To do</a>', index)
    assert re.search(r'sort=frequency"[^>]*aria-label="Detections">#</a>', index)


def test_screen_reader_names_on_charts_and_bare_controls(client):
    """The screen-reader names on the chart canvases and the two icon-only controls."""
    index = client.get("/?cls=bird&scope=all").text
    species = client.get(f"{PAGE}&mode=all&n=5").text
    for html in (index, species):
        canvases = re.findall(r"<canvas [^>]*>", html)
        assert canvases
        for cv in canvases:
            assert re.search(r'data-cols="[^",]+(,[^",]+)+"', cv), cv
    assert re.search(r'<input class="remarks"[^>]*aria-label="Remarks"', species)
    assert re.search(r'class="addsp-cancel"[^>]*aria-label="Cancel"', species)


def test_how_to_review_renders_with_no_detection_store(tmp_path, monkeypatch, review_dir,
                                                       neutral_deployments):
    """A fresh install has relabel rows in synonyms.csv but no store to read a name from."""
    monkeypatch.setattr(settings.config, "db_path",
                        lambda profile: tmp_path / f"no-{profile}.sqlite")
    from fastapi.testclient import TestClient

    from webapp.app import app
    with TestClient(app) as c:
        r = c.get("/how-to-review?cls=bird")
    assert r.status_code == 200
    assert "Labels shown under another name" in r.text


def test_every_page_carries_the_toast_live_region(client):
    for path in ("/?cls=bird&scope=all", f"{PAGE}&mode=all&n=5", "/how-to-review?cls=bird"):
        html = client.get(path).text
        assert '<div id="toast" class="toast" role="status" aria-live="polite"></div>' in html


def test_random_mode_controls_carry_tooltips(client):
    html = client.get(f"{PAGE}&mode=random&n=5").text
    assert re.search(r'<select name="mode"[^>]*title="[^"]+"', html)
    assert re.search(r'<span class="rp-stage" title="[^"]+"', html)


def test_how_to_review_page_is_linked_and_open_to_helpers(client, review_dir, access, sam):  # noqa: F811
    html = client.get("/?cls=bird&scope=all").text
    assert 'href="/how-to-review' in html
    r = client.get("/how-to-review?cls=bird")
    assert r.status_code == 200
    for text in reviews.VERDICT_HELP.values():
        assert text in r.text
    assert 'href="/about?cls=bird"' in r.text
    assert 'id="traps"' in r.text
    # a helper reads it too, without the owner-only storage link
    r = client.get("/how-to-review?cls=bird", headers=sam)
    assert r.status_code == 200 and 'href="/deployments' not in r.text


def test_about_page_names_every_detector_and_source(client, review_dir, access, sam):  # noqa: F811
    html = client.get("/?cls=bird&scope=all").text
    assert 'href="/about?cls=bird"' in html
    r = client.get("/about?cls=bird")
    assert r.status_code == 200
    body = re.sub(r'\s+', ' ', r.text)
    plain = re.sub(r'<sup>.*?</sup>', '', body)  # without the footnote markers
    # every detector is named on a bird page, with its classes
    assert '<b>BirdNET 2.4</b> for birds' in plain and '<b>VicFrogNET</b> for frogs' in plain
    assert 'and <b>Perch</b> for every class.' in plain
    # every source has a link and its footnote
    for anchor in ("src-birdnet", "src-vicfrognet", "src-perch", "src-xeno-canto",
                   "src-inaturalist", "src-wikimedia", "src-gbif", "src-ala"):
        assert f'href="#{anchor}"' in body and f'id="{anchor}"' in body, anchor
    assert "doi.org/10.5281/zenodo.17773400" in body      # VicFrogNET's Zenodo concept DOI
    assert "ror.org/018n2ja79" in body                    # the ALA's requested acknowledgement
    assert client.get("/about?cls=bird", headers=sam).status_code == 200   # helpers too
    assert 'href="/how-to-review?cls=bird"' in body


def test_known_traps_come_from_the_site_file_when_it_exists(client, tmp_path, monkeypatch):
    from webapp import app as app_module
    site = tmp_path / "templates" / "site"
    site.mkdir(parents=True)
    (site / "known-traps.html").write_text("<h3>A trap only this site has</h3>")
    monkeypatch.setattr(app_module, "SITE_TRAPS_TEMPLATE", site / "known-traps.html")
    env = app_module.templates.env
    assert env.loader is not None and env.cache is not None
    monkeypatch.setattr(env, "loader", jinja2.ChoiceLoader(
        [jinja2.FileSystemLoader(str(tmp_path / "templates")), env.loader]))
    env.cache.clear()
    r = client.get("/how-to-review?cls=bird")
    assert r.status_code == 200 and "A trap only this site has" in r.text
    assert "None is recorded for this site yet" not in r.text


def test_known_traps_section_reads_without_the_site_file(client, tmp_path, monkeypatch):
    from webapp import app as app_module
    monkeypatch.setattr(app_module, "SITE_TRAPS_TEMPLATE", tmp_path / "absent.html")
    r = client.get("/how-to-review?cls=bird")
    assert r.status_code == 200 and 'id="traps"' in r.text
    assert "None is recorded for this site yet" in r.text


def test_how_to_review_lists_every_relabel_row(client):
    """The How to review page lists each relabel row's note and the name it is shown as."""
    from markupsafe import escape

    from webapp import db
    db.relabels.cache_clear()
    html = client.get("/how-to-review?cls=bird").text
    rows = db.relabels()
    assert rows, "the shipped file has relabel rows"
    assert html.count("<h3>Labels shown under another name</h3>") == 1
    for r in rows:
        assert escape(r["note"]) in html, r["scientific_name"]
        assert escape(db.display_name_for(r["canonical_name"], None)) in html
