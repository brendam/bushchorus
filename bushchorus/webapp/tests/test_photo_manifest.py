"""Tests for photo_assets.write_photo_manifest(), which merges photo_sources.csv runs by
scientific name."""
import csv

import photo_assets


def _row(common, sci, author="A. Photographer", source="inat", file="_PHOTO_x.jpg"):
    return {"common_name": common, "scientific_name": sci, "source": source,
            "license": "CC-BY 4.0", "author": author,
            "page_url": "https://example/p", "file": file}


def _read(csv_path):
    with csv_path.open(newline="") as f:
        rd = csv.DictReader(f)
        return rd.fieldnames, {r["scientific_name"]: r for r in rd}


def test_writes_canonical_header_keyed_on_scientific_name(tmp_path):
    out = tmp_path / "photo_sources.csv"
    photo_assets.write_photo_manifest(out, [_row("Little Raven", "Corvus mellori")])
    header, rows = _read(out)
    assert header == photo_assets.PHOTO_CSV_FIELDS
    assert set(rows) == {"Corvus mellori"}


def test_rerun_preserves_earlier_species(tmp_path):
    out = tmp_path / "photo_sources.csv"
    photo_assets.write_photo_manifest(out, [_row("Australian Magpie", "Gymnorhina tibicen")])
    photo_assets.write_photo_manifest(out, [_row("Little Raven", "Corvus mellori")])
    _, rows = _read(out)
    assert set(rows) == {"Gymnorhina tibicen", "Corvus mellori"}


def test_fresh_overrides_prior_same_species(tmp_path):
    out = tmp_path / "photo_sources.csv"
    photo_assets.write_photo_manifest(out, [_row("Magpie", "Gymnorhina tibicen", author="old")])
    photo_assets.write_photo_manifest(out, [_row("Magpie", "Gymnorhina tibicen", author="new")])
    _, rows = _read(out)
    assert len(rows) == 1
    assert rows["Gymnorhina tibicen"]["author"] == "new"


def test_same_common_name_distinct_species_not_merged(tmp_path):
    out = tmp_path / "photo_sources.csv"
    photo_assets.write_photo_manifest(out, [
        _row("Thornbill", "Acanthiza reguloides"),
        _row("Thornbill", "Acanthiza pusilla")])
    _, rows = _read(out)
    assert set(rows) == {"Acanthiza reguloides", "Acanthiza pusilla"}


def test_prior_schema_drift_is_coerced(tmp_path):
    """An existing manifest with other columns is rewritten to PHOTO_CSV_FIELDS, keeping
    its rows."""
    out = tmp_path / "photo_sources.csv"
    with out.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["common_name", "scientific_name", "source",
                                          "legacy_extra"])
        w.writeheader()
        w.writerow({"common_name": "Magpie", "scientific_name": "Gymnorhina tibicen",
                    "source": "commons", "legacy_extra": "junk"})
    photo_assets.write_photo_manifest(out, [_row("Little Raven", "Corvus mellori")])
    header, rows = _read(out)
    assert header is not None
    assert header == photo_assets.PHOTO_CSV_FIELDS
    assert set(rows) == {"Gymnorhina tibicen", "Corvus mellori"}
    assert rows["Gymnorhina tibicen"]["source"] == "commons"
    assert rows["Gymnorhina tibicen"]["license"] == ""  # a column the old file lacked is blank
    assert "legacy_extra" not in header
