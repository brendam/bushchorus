"""Tests for location.py, which finds a deployment's coordinates."""
from __future__ import annotations

import struct

import pytest

import location

# --- helpers: build a tiny in-memory WAV with an optional GUANO `guan` chunk ----

def _chunk(cid: bytes, data: bytes) -> bytes:
    out = cid + struct.pack("<I", len(data)) + data
    if len(data) & 1:          # RIFF chunks are padded to even length
        out += b"\x00"
    return out


# The PCM format chunk (`fmt `): mono, 48 kHz, 16-bit. guano-py reads the WAV through the
# `wave` module, which rejects an unknown format tag.
_PCM_FMT = struct.pack("<HHIIHH", 1, 1, 48000, 96000, 2, 16)


def _wav(guano_text: str | None) -> bytes:
    body = b"WAVE"
    body += _chunk(b"fmt ", _PCM_FMT)
    body += _chunk(b"data", b"\x01\x02\x03")   # odd length, so _chunk pads it
    if guano_text is not None:
        body += _chunk(b"guan", guano_text.encode("utf-8"))
    return b"RIFF" + struct.pack("<I", len(body)) + body


# Invented coordinates for the GUANO fixture and the private-sidecar tests.
FAKE_LAT, FAKE_LON = -37.234500, 144.345600

GUANO = (
    "GUANO|Version: 1.0\n"
    "Make: Open Acoustic Devices\n"
    "Model: AudioMoth\n"
    "Timestamp: 2024-09-12T02:47:37\n"
    f"Loc Position: {FAKE_LAT} {FAKE_LON}\n"
)


# --- read_guano_location -------------------------------------------------------

def test_guano_location_parsed_from_wav(tmp_path):
    p = tmp_path / "rec.wav"
    p.write_bytes(_wav(GUANO))
    assert location.read_guano_location(p) == pytest.approx((FAKE_LAT, FAKE_LON))


def test_guano_location_none_when_no_guan_chunk(tmp_path):
    p = tmp_path / "rec.wav"
    p.write_bytes(_wav(None))
    assert location.read_guano_location(p) is None


def test_guano_location_none_when_field_absent(tmp_path):
    p = tmp_path / "rec.wav"
    p.write_bytes(_wav("Make: AudioMoth\nModel: AudioMoth\n"))
    assert location.read_guano_location(p) is None


def test_guano_location_none_for_non_wav(tmp_path):
    p = tmp_path / "notawav.wav"
    p.write_bytes(b"this is not a RIFF file at all")
    assert location.read_guano_location(p) is None


# --- parse_deployment_sidecar --------------------------------------------------

def test_sidecar_parsed(tmp_path):
    (tmp_path / "DEPLOYMENT.txt").write_text(
        "# hand-entered\n"
        "Latitude   : -37.56\n"
        "Longitude  : 143.85\n"
        "Timezone   : Australia/Melbourne\n"
        "Notes      : exact GPS\n"
    )
    side = location.parse_deployment_sidecar(tmp_path)
    assert side is not None
    assert side["lat"] == pytest.approx(-37.56)
    assert side["lon"] == pytest.approx(143.85)
    assert side["tz"] == "Australia/Melbourne"


def test_sidecar_blank_timezone_is_none(tmp_path):
    (tmp_path / "DEPLOYMENT.txt").write_text(
        "Latitude : -37.56\nLongitude : 143.85\nTimezone :\n"
    )
    side = location.parse_deployment_sidecar(tmp_path)
    assert side is not None
    assert side["tz"] is None


def test_sidecar_missing_file_returns_none(tmp_path):
    assert location.parse_deployment_sidecar(tmp_path) is None


def test_sidecar_without_coords_returns_none(tmp_path):
    (tmp_path / "DEPLOYMENT.txt").write_text("Notes : no coords here\n")
    assert location.parse_deployment_sidecar(tmp_path) is None


# --- resolve_location: priority GUANO > sidecar > config -----------------------

def _dep(**kw):
    d = {"id": "site/loc", "lat": None, "lon": None,
         "coords_placeholder": True, "tz": None}
    d.update(kw)
    return d


def test_resolve_prefers_guano(tmp_path):
    (tmp_path / "rec.wav").write_bytes(_wav(GUANO))
    (tmp_path / "DEPLOYMENT.txt").write_text("Latitude:1\nLongitude:2\n")
    dep = _dep(lat=10.0, lon=20.0, coords_placeholder=False)
    loc = location.resolve_location(dep, tmp_path)
    assert loc is not None
    assert (round(loc.lat, 3), round(loc.lon, 3)) == (-37.234, 144.346)
    assert loc.source == "guano"


def test_resolve_falls_back_to_sidecar(tmp_path):
    (tmp_path / "rec.wav").write_bytes(_wav(None))      # no GUANO
    (tmp_path / "DEPLOYMENT.txt").write_text(
        "Latitude : -37.56\nLongitude : 143.85\n")
    dep = _dep(lat=10.0, lon=20.0, coords_placeholder=False)
    loc = location.resolve_location(dep, tmp_path)
    assert loc is not None
    assert loc.source == "sidecar"
    assert loc.lat == pytest.approx(-37.56)


def test_resolve_falls_back_to_config_gps(tmp_path):
    dep = _dep(lat=-36.76, lon=144.28, coords_placeholder=False)
    loc = location.resolve_location(dep, tmp_path)        # empty dir
    assert loc is not None
    assert loc.source == "config"
    assert loc.lat == pytest.approx(-36.76)


def test_resolve_rejects_placeholder_config_coords(tmp_path):
    dep = _dep(lat=-36.76, lon=144.28, coords_placeholder=True)
    assert location.resolve_location(dep, tmp_path) is None


def test_resolve_none_when_nothing_available(tmp_path):
    assert location.resolve_location(_dep(), tmp_path) is None


def test_resolve_empty_string_config_coords_do_not_crash(tmp_path):
    # step03_aggregate's stub entry for an unregistered folder has lat="" and lon="".
    dep = _dep(lat="", lon="", coords_placeholder=False)
    assert location.resolve_location(dep, tmp_path) is None


# --- write_deployment_sidecar (round-trips through the parser) ------------------

def test_write_sidecar_roundtrips(tmp_path):
    location.write_deployment_sidecar(tmp_path, -37.56, 143.85, notes="typed in")
    side = location.parse_deployment_sidecar(tmp_path)
    assert side is not None
    assert side["lat"] == pytest.approx(-37.56)
    assert side["lon"] == pytest.approx(143.85)


# --- require_locations: the processing-step gate -------------------------------

def _dirmap(mapping):
    """An `audio_dir_for` callable that looks up the deployment id in *mapping*."""
    return lambda dep: mapping.get(dep["id"])


def test_gate_passes_when_all_resolvable(tmp_path):
    dep = _dep(id="site-a/loc-1", lat=-36.76, lon=144.28, coords_placeholder=False)
    resolved = location.require_locations(
        [dep], _dirmap({"site-a/loc-1": tmp_path}), interactive=False)
    assert resolved["site-a/loc-1"].source == "config"


def test_gate_errors_non_interactive_when_missing(tmp_path):
    dep = _dep(id="site-a/loc-9")
    with pytest.raises(location.MissingLocationError) as exc:
        location.require_locations(
            [dep], _dirmap({"site-a/loc-9": tmp_path}), interactive=False)
    assert str(exc.value).startswith("no position for: site-a/loc-9.")


def test_gate_prompts_and_writes_sidecar_when_interactive(tmp_path):
    dep = _dep(id="site-a/loc-9")
    answers = iter(["-37.56", "143.85"])             # lat then lon
    logged: list[str] = []
    resolved = location.require_locations(
        [dep], _dirmap({"site-a/loc-9": tmp_path}),
        interactive=True, prompt=lambda _msg: next(answers), log=logged.append)
    assert resolved["site-a/loc-9"].lat == pytest.approx(-37.56)
    side = location.parse_deployment_sidecar(tmp_path)
    assert side is not None
    assert side["lon"] == pytest.approx(143.85)
    assert logged[0].startswith("[position] site-a/loc-9 has no position.")
    assert "position" in (tmp_path / "DEPLOYMENT.txt").read_text().splitlines()[0]


# --- GUANO vs sidecar discrepancy warning --------------------------------------

def test_resolve_warns_when_guano_far_from_sidecar(tmp_path):
    (tmp_path / "rec.wav").write_bytes(_wav(GUANO))         # -37.2345,144.3456
    (tmp_path / "DEPLOYMENT.txt").write_text(               # ~10 km away
        "Latitude : -37.30\nLongitude : 144.42\n")
    msgs = []
    loc = location.resolve_location(_dep(), tmp_path, warn=msgs.append)
    assert loc is not None
    assert loc.source == "guano"                            # GUANO is still used
    assert msgs and "m from" in msgs[0]


def test_resolve_no_warn_when_guano_near_sidecar(tmp_path):
    (tmp_path / "rec.wav").write_bytes(_wav(GUANO))
    (tmp_path / "DEPLOYMENT.txt").write_text(               # ~7 m away
        "Latitude : -37.2345\nLongitude : 144.34552\n")
    msgs = []
    location.resolve_location(_dep(), tmp_path, warn=msgs.append)
    assert msgs == []


def test_resolve_no_warn_without_warn_callback(tmp_path):
    (tmp_path / "rec.wav").write_bytes(_wav(GUANO))
    (tmp_path / "DEPLOYMENT.txt").write_text("Latitude:-37.9\nLongitude:144.9\n")
    # far from GUANO, with no warn callback
    loc = location.resolve_location(_dep(), tmp_path)
    assert loc is not None
    assert loc.source == "guano"


# --- DEPLOYMENT.private.txt override -------------------------------------------
# The tracked DEPLOYMENT.txt is coarsened for publication. An untracked
# DEPLOYMENT.private.txt beside it carries the precise coordinates, used in its place.

def test_private_sidecar_overrides_coordinates(tmp_path):
    (tmp_path / "DEPLOYMENT.txt").write_text(
        "Latitude   : -37.23\n"
        "Longitude  : 144.35\n"
        "Timezone   : Australia/Melbourne\n"
    )
    (tmp_path / "DEPLOYMENT.private.txt").write_text(
        "# precise location — untracked\n"
        f"Latitude   : {FAKE_LAT}\n"
        f"Longitude  : {FAKE_LON}\n"
    )
    side = location.parse_deployment_sidecar(tmp_path)
    assert side is not None
    assert side["lat"] == pytest.approx(FAKE_LAT)
    assert side["lon"] == pytest.approx(FAKE_LON)
    # a field the private file does not carry still comes from the tracked file
    assert side["tz"] == "Australia/Melbourne"


def test_private_sidecar_can_override_timezone_too(tmp_path):
    (tmp_path / "DEPLOYMENT.txt").write_text(
        "Latitude : -37.23\nLongitude : 144.35\nTimezone :\n")
    (tmp_path / "DEPLOYMENT.private.txt").write_text(
        "Timezone : Australia/Melbourne\n")
    side = location.parse_deployment_sidecar(tmp_path)
    assert side is not None
    assert side["tz"] == "Australia/Melbourne"
    assert side["lat"] == pytest.approx(-37.23)      # coords still from tracked


def test_private_sidecar_without_coords_falls_back_to_tracked(tmp_path):
    (tmp_path / "DEPLOYMENT.txt").write_text(
        "Latitude : -37.23\nLongitude : 144.35\n")
    (tmp_path / "DEPLOYMENT.private.txt").write_text("Notes : no coords here\n")
    side = location.parse_deployment_sidecar(tmp_path)
    assert side is not None
    assert side["lat"] == pytest.approx(-37.23)
    assert side["lon"] == pytest.approx(144.35)


def test_private_sidecar_alone_is_enough(tmp_path):
    (tmp_path / "DEPLOYMENT.private.txt").write_text(
        f"Latitude : {FAKE_LAT}\nLongitude : {FAKE_LON}\n")
    side = location.parse_deployment_sidecar(tmp_path)
    assert side is not None
    assert side["lat"] == pytest.approx(FAKE_LAT)


def test_discrepancy_check_uses_the_precise_private_sidecar(tmp_path):
    """With the tracked file alone, the discrepancy warning would fire. The private file's
    coordinates are the ones compared."""
    (tmp_path / "rec.wav").write_bytes(_wav(GUANO))       # FAKE_LAT, FAKE_LON
    (tmp_path / "DEPLOYMENT.txt").write_text(            # ~630 m from GUANO
        "Latitude : -37.23\nLongitude : 144.35\n")
    (tmp_path / "DEPLOYMENT.private.txt").write_text(
        f"Latitude : {FAKE_LAT}\nLongitude : {FAKE_LON}\n")
    msgs = []
    loc = location.resolve_location(_dep(), tmp_path, warn=msgs.append)
    assert loc is not None
    assert loc.source == "guano"
    assert msgs == []
