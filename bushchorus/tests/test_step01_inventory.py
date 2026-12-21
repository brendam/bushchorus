"""Tests for the reports/inventory.csv that step01_inventory writes."""
from __future__ import annotations

import csv

import config
import step01_inventory as inv


def test_no_recordings_writes_a_header_only_inventory(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "REPORTS", tmp_path / "reports")
    monkeypatch.setattr(config, "DEPLOYMENTS", [])
    inv.main()
    with (tmp_path / "reports" / "inventory.csv").open(newline="") as f:
        rows = list(csv.reader(f))
    assert rows == [inv.INVENTORY_COLUMNS]
    assert {"deployment_id", "source", "skip", "sample_rate", "size_bytes"} <= set(rows[0])


def test_each_wav_in_a_deployment_folder_gets_a_row(tmp_path, monkeypatch, neutral_deployments):
    import wave
    monkeypatch.setattr(config, "REPORTS", tmp_path / "reports")
    monkeypatch.setattr(config, "deployment_audio_dir",
                        lambda dep: tmp_path / "data" / dep["id"])
    folder = tmp_path / "data" / neutral_deployments[0]["id"]
    folder.mkdir(parents=True)
    for name in ("20240912_051842.WAV", "20240912_052050.wav"):
        with wave.open(str(folder / name), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(48000)
            w.writeframes(b"\0\0" * 480)
    (folder / "notes.txt").write_text("not a recording")

    inv.main()

    with (tmp_path / "reports" / "inventory.csv").open(newline="") as f:
        rows = list(csv.DictReader(f))
    assert [r["file"] for r in rows] == ["20240912_051842.WAV", "20240912_052050.wav"]
    assert {r["deployment_id"] for r in rows} == {neutral_deployments[0]["id"]}
    assert {r["sample_rate"] for r in rows} == {"48000"}
    assert all(r["parsed_ok"] == "True" and int(r["size_bytes"]) == 44 + 960 for r in rows)


def test_summary_line_prints_a_half_hour_offset(tmp_path, monkeypatch, neutral_deployments, capsys):
    # A comment at UTC+9:30 gives a 9.5 h offset; the summary line must print it, not raise.
    monkeypatch.setattr(config, "REPORTS", tmp_path / "reports")
    monkeypatch.setattr(config, "deployment_audio_dir",
                        lambda dep: tmp_path / "data" / dep["id"])
    folder = tmp_path / "data" / neutral_deployments[0]["id"]
    folder.mkdir(parents=True)
    comment = "Recorded at 06:00:00 15/06/2024 (UTC+9:30) by AudioMoth 24 at medium gain."
    (folder / "20240615_060000.WAV").write_bytes(
        b"RIFF\x00\x00\x00\x00WAVEfmt " + comment.encode("latin1"))

    inv.main()

    line = next(row for row in capsys.readouterr().out.splitlines()
                if row.startswith(neutral_deployments[0]["id"]))
    assert "fn=UTC+9.5" in line
