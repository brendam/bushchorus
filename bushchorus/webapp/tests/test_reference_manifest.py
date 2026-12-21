"""Tests for references.py's reference sidecars and the reference_sources.csv manifest."""
import csv

import references


def _make_folder(root, sci, common, audio="_REFERENCE_x_XC1.mp3", sidecar=True):
    d = root / references.safe(sci)
    d.mkdir(parents=True)
    (d / audio).write_bytes(b"audio")
    if sidecar:
        references.write_sidecar(d, {
            "common_name": common, "scientific_name": sci, "source": "XC",
            "type": "call", "region": "Australia",
            "record": "https://example/XC1",
            "license": "http://creativecommons.org/licenses/by-nc-sa/4.0/",
            "attribution": "A. Birder (Xeno-canto XC1), "
                           "http://creativecommons.org/licenses/by-nc-sa/4.0/",
            "file": audio, "n_clips": "1"})
    return d


def _parsed(d):
    """The sidecar row for *d*, asserting that it parsed."""
    row = references.parse_sidecar(d)
    assert row is not None, d
    return row


def test_write_then_parse_sidecar_roundtrip(tmp_path):
    d = _make_folder(tmp_path, "Corvus mellori", "Little Raven")
    row = _parsed(d)
    assert row["scientific_name"] == "Corvus mellori"
    assert row["common_name"] == "Little Raven"
    assert row["source"] == "XC"
    assert row["type"] == "call"
    assert row["region"] == "Australia"
    assert row["record"] == "https://example/XC1"
    assert row["license"].endswith("by-nc-sa/4.0/")
    assert "A. Birder" in row["attribution"]
    assert row["file"] == "_REFERENCE_x_XC1.mp3"


def test_parse_sidecar_missing_returns_none(tmp_path):
    d = tmp_path / "Empty_species"
    d.mkdir()
    assert references.parse_sidecar(d) is None


def test_parse_sidecar_reads_only_the_canonical_labels(tmp_path):
    """A field is read only from its own labelled line. Type and region inside the Source
    line stay in `source`."""
    d = tmp_path / "Gymnorhina_tibicen"
    d.mkdir()
    (d / "_REFERENCE_y.wav").write_bytes(b"a")
    (d / "_REFERENCE_source.txt").write_text(
        "Species: Australian Magpie (Gymnorhina tibicen)\n"
        "Source: XC  type: call  region: Australia, CC-BY-4.0\n"
        "Record: https://example/XC9\n")
    row = _parsed(d)
    assert row["source"] == "XC  type: call  region: Australia, CC-BY-4.0"
    assert row["type"] == ""
    assert row["region"] == ""
    assert row["attribution"] == ""
    assert row["license"] == ""


def test_write_manifest_recovers_skipped_from_sidecar(tmp_path):
    clips = tmp_path / "clips"
    reports = tmp_path / "reports"
    reports.mkdir()
    csv_path = reports / "reference_sources.csv"

    _make_folder(clips, "Gymnorhina tibicen", "Australian Magpie")  # an earlier run's species
    new = _make_folder(clips, "Corvus mellori", "Little Raven")  # this run's species
    fresh = [_parsed(new)]

    n = references.write_manifest(csv_path, fresh, {"Gymnorhina tibicen"}, clips)

    rows = list(csv.DictReader(csv_path.open()))
    assert n == 2
    assert {r["scientific_name"] for r in rows} == {
        "Gymnorhina tibicen", "Corvus mellori"}


def test_write_manifest_enforces_canonical_schema(tmp_path):
    """A prior CSV with an older column set is rewritten under CSV_FIELDS, keeping its
    values."""
    clips = tmp_path / "clips"
    clips.mkdir()
    reports = tmp_path / "reports"
    reports.mkdir()
    csv_path = reports / "reference_sources.csv"
    with csv_path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=[
            "common_name", "scientific_name", "source", "type", "region",
            "n_clips", "license", "attribution"])
        w.writeheader()
        w.writerow({"common_name": "Pobblebonk", "scientific_name":
                    "Limnodynastes dumerilii", "source": "VicFrogNET-train",
                    "type": "call", "region": "SE Australia", "n_clips": "3",
                    "license": "CC-BY-4.0", "attribution": "VicFrogNET team"})

    new = _make_folder(clips, "Corvus mellori", "Little Raven")
    references.write_manifest(csv_path, [_parsed(new)], set(), clips)

    with csv_path.open(newline="") as f:
        rd = csv.DictReader(f)
        assert rd.fieldnames == references.CSV_FIELDS
        rows = {r["scientific_name"]: r for r in rd}
    assert set(rows) == {"Limnodynastes dumerilii", "Corvus mellori"}
    assert rows["Limnodynastes dumerilii"]["n_clips"] == "3"
    assert rows["Limnodynastes dumerilii"]["attribution"] == "VicFrogNET team"
