"""BirdNET week numbers and the --week argument in step02_run_birdnet.py."""

import step02_run_birdnet as rb
from webapp.tests._helpers import LOC_1


def test_birdnet_week_in_range():
    from datetime import datetime
    for m in range(1, 13):
        for d in (1, 8, 15, 23, 28):
            w = rb.birdnet_week(datetime(2024, m, d))
            assert 1 <= w <= 48


def test_midpoint_week_none_when_no_dates(tmp_path, monkeypatch):
    (tmp_path / "not-a-date.WAV").write_bytes(b"x")
    monkeypatch.setattr(rb.config, "deployment_audio_dir", lambda dep: tmp_path)
    assert rb.deployment_midpoint_week({"path": "x"}) is None


def test_midpoint_week_valid_when_dates_present(tmp_path, monkeypatch):
    (tmp_path / "20240912_100000.WAV").write_bytes(b"x")
    (tmp_path / "20240918_100000.WAV").write_bytes(b"x")
    monkeypatch.setattr(rb.config, "deployment_audio_dir", lambda dep: tmp_path)
    w = rb.deployment_midpoint_week({"path": "x"})
    assert w is not None and 1 <= w <= 48


def _capture_cmd(monkeypatch, mod, audio_dir, tmp_out):
    captured = {}
    # Coordinates for the geo branch. The stub WAVs carry no GUANO.
    (audio_dir / "DEPLOYMENT.txt").write_text("Latitude: -36.76\nLongitude: 144.28\n")
    monkeypatch.setattr(mod.config, "deployment_audio_dir", lambda dep: audio_dir)
    monkeypatch.setattr(mod.config, "raw_out_dir", lambda dep, profile: tmp_out)
    monkeypatch.setattr(mod.subprocess, "call", lambda cmd: captured.setdefault("cmd", cmd) or 0)
    return captured


def test_geo_branch_omits_week_when_unknown(tmp_path, monkeypatch, neutral_deployments):
    audio = tmp_path / "audio"
    audio.mkdir()
    (audio / "no-date.WAV").write_bytes(b"x")        # -> week None
    cap = _capture_cmd(monkeypatch, rb, audio, tmp_path / "out")
    dep = rb.config.get_deployment(LOC_1)
    rb.run_deployment(dep, "birds", 0.5, 4)
    cmd = cap["cmd"]
    assert "--week" not in cmd
    assert "--lat" in cmd and "--lon" in cmd


def test_geo_branch_includes_valid_week(tmp_path, monkeypatch, neutral_deployments):
    audio = tmp_path / "audio"
    audio.mkdir()
    (audio / "20241015_080000.WAV").write_bytes(b"x")  # mid-October
    cap = _capture_cmd(monkeypatch, rb, audio, tmp_path / "out")
    dep = rb.config.get_deployment(LOC_1)
    rb.run_deployment(dep, "birds", 0.5, 4)
    cmd = cap["cmd"]
    assert "--week" in cmd
    wk = int(cmd[cmd.index("--week") + 1])
    assert wk == 39


def test_birdnet3_gets_the_position_and_no_week(tmp_path, monkeypatch, neutral_deployments):
    audio = tmp_path / "audio"
    audio.mkdir()
    (audio / "20241015_080000.WAV").write_bytes(b"x")
    cap = _capture_cmd(monkeypatch, rb, audio, tmp_path / "out")
    dep = rb.config.get_deployment(LOC_1)
    rb.run_deployment(dep, "birdnet3", 0.1, 4)
    cmd = cap["cmd"]
    assert "--week" not in cmd
    assert "--lat" in cmd and "--lon" in cmd
