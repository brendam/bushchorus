"""Tests for audio_validate, the gate a newly fetched reference clip passes."""
from __future__ import annotations

import math
import shutil  # noqa: F401 (read by the needs_ffmpeg skipif string below)
import struct
import wave
from pathlib import Path

import pytest

import audio_validate as av

# ---------------------------------------------------------------- synth helpers

def write_wav(path: Path, *, amplitude: float, seconds: float = 1.0,
              rate: int = 48000, freq: float = 440.0) -> Path:
    """A mono 16-bit sine at *amplitude* (0..1 of full scale). amplitude=0 is silence."""
    n = int(rate * seconds)
    peak = int(round(amplitude * 32767))
    frames = bytearray()
    for i in range(n):
        v = int(round(peak * math.sin(2 * math.pi * freq * i / rate)))
        v = max(-32768, min(32767, v))
        frames += struct.pack("<h", v)
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(bytes(frames))
    return path


def write_square_wav(path: Path, *, seconds: float = 1.0, rate: int = 48000) -> Path:
    """A full-scale square wave — every sample pinned at +/- full scale, i.e. clipped."""
    n = int(rate * seconds)
    frames = bytearray()
    for i in range(n):
        frames += struct.pack("<h", 32767 if (i // 60) % 2 == 0 else -32768)
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(bytes(frames))
    return path


# pytest evaluates a string skipif condition in this module's namespace as each test is set up.
# A callable passed to skipif is truthy and would skip every test.
needs_ffmpeg = pytest.mark.skipif("shutil.which('ffmpeg') is None",
                                  reason="ffmpeg not on PATH")


# ---------------------------------------------------------------- byte sniffing

def test_sniff_wav_bytes(tmp_path):
    """RIFF/WAVE bytes sniff as .wav whatever the file's extension."""
    p = write_wav(tmp_path / "x.bin", amplitude=0.5)
    assert av.sniff_extension(p) == ".wav"


def test_sniff_mp3_id3():
    assert av.sniff_extension_from_bytes(b"ID3\x04\x00\x00\x00\x00\x00\x00rest") == ".mp3"


def test_sniff_mp3_frame_sync():
    assert av.sniff_extension_from_bytes(b"\xff\xfb\x90\x64" + b"\x00" * 32) == ".mp3"


def test_sniff_flac():
    assert av.sniff_extension_from_bytes(b"fLaC\x00\x00\x00\x22" + b"\x00" * 32) == ".flac"


def test_sniff_ogg():
    assert av.sniff_extension_from_bytes(b"OggS\x00\x02" + b"\x00" * 32) == ".ogg"


def test_sniff_m4a():
    data = b"\x00\x00\x00\x20ftypM4A \x00\x00\x00\x00" + b"\x00" * 16
    assert av.sniff_extension_from_bytes(data) == ".m4a"


def test_sniff_unknown_returns_none():
    assert av.sniff_extension_from_bytes(b"<html><body>nope</body></html>") is None


def test_rename_to_sniffed_wav_bytes_under_mp3_name(tmp_path):
    """WAV bytes saved under a .mp3 name are renamed to the same stem with .wav."""
    p = write_wav(tmp_path / "_REFERENCE_Genus_species_XC1_1.mp3", amplitude=0.5)
    out = av.rename_to_sniffed(p)
    assert out.suffix == ".wav"
    assert out.name == "_REFERENCE_Genus_species_XC1_1.wav"
    assert out.exists() and not p.exists()


def test_rename_to_sniffed_leaves_correct_name_alone(tmp_path):
    p = write_wav(tmp_path / "already.wav", amplitude=0.5)
    out = av.rename_to_sniffed(p)
    assert out == p and out.exists()


def test_rename_to_sniffed_unknown_bytes_keeps_name(tmp_path):
    """Unidentifiable bytes keep the name they arrived with."""
    p = tmp_path / "mystery.mp3"
    p.write_bytes(b"\x01\x02\x03\x04" * 64)
    assert av.rename_to_sniffed(p) == p


# ---------------------------------------------------------------- measurement

@needs_ffmpeg
def test_measure_silence(tmp_path):
    m = av.measure(write_wav(tmp_path / "s.wav", amplitude=0.0))
    assert m.peak_db is not None and m.peak_db < -50
    assert m.duration_s == pytest.approx(1.0, abs=0.05)


@needs_ffmpeg
def test_measure_normal(tmp_path):
    m = av.measure(write_wav(tmp_path / "n.wav", amplitude=0.25))
    assert m.peak_db is not None
    assert -50 < m.peak_db < -0.1
    assert m.mean_db is not None and m.mean_db < m.peak_db


@needs_ffmpeg
def test_measure_clipped(tmp_path):
    m = av.measure(write_square_wav(tmp_path / "c.wav"))
    assert m.peak_db is not None and m.peak_db >= -0.1


@needs_ffmpeg
def test_measure_unreadable_file(tmp_path):
    p = tmp_path / "junk.wav"
    p.write_bytes(b"not audio at all")
    m = av.measure(p)
    assert m.peak_db is None and m.error


# ---------------------------------------------------------------- verdicts

def test_verdict_silent():
    assert av.verdict(-66.8) == av.SILENT


def test_verdict_clipped():
    assert av.verdict(-0.1) == av.CLIPPED
    assert av.verdict(0.0) == av.CLIPPED


def test_verdict_ok():
    assert av.verdict(-25.1) == av.OK
    assert av.verdict(-0.2) == av.OK
    assert av.verdict(-50.0) == av.OK        # the floor is exclusive: < -50 is silent


def test_verdict_unmeasured_is_not_a_pass():
    """A missing peak measurement gets the UNMEASURED verdict."""
    assert av.verdict(None) == av.UNMEASURED


def test_only_silent_is_refused():
    assert av.is_refused(av.SILENT)
    assert not av.is_refused(av.CLIPPED)     # hot field recordings are kept, flagged
    assert not av.is_refused(av.OK)
    assert not av.is_refused(av.UNMEASURED)


# ---------------------------------------------------------------- the gate

@needs_ffmpeg
def test_validate_refuses_silent_and_quarantines(tmp_path):
    dest = tmp_path / "clips" / "Genus_species" / "_REFERENCE_Genus_species_XC1_1.wav"
    write_wav(dest, amplitude=0.0)
    q = tmp_path / "rejects"
    r = av.validate_saved_audio(dest, clip_id="XC1", source="XC", quarantine_dir=q)
    assert r.verdict == av.SILENT
    assert not r.accepted
    assert not dest.exists(), "a refused clip must not stay in clips/"
    # The refused clip is kept in quarantine_dir.
    assert r.path is not None and r.path.exists()
    assert q in r.path.parents


@needs_ffmpeg
def test_validate_keeps_clipped_and_flags_it(tmp_path):
    dest = tmp_path / "clips" / "Genus_species" / "_REFERENCE_Genus_species_XC2_1.wav"
    write_square_wav(dest)
    r = av.validate_saved_audio(dest, clip_id="XC2", source="XC",
                               quarantine_dir=tmp_path / "rejects")
    assert r.verdict == av.CLIPPED
    assert r.accepted, "most clipped clips are ordinary hot field recordings"
    assert dest.exists()
    assert r.flagged


@needs_ffmpeg
def test_validate_accepts_normal(tmp_path):
    dest = tmp_path / "clips" / "Genus_species" / "_REFERENCE_Genus_species_XC3_1.wav"
    write_wav(dest, amplitude=0.25)
    r = av.validate_saved_audio(dest, clip_id="XC3", source="XC",
                               quarantine_dir=tmp_path / "rejects")
    assert r.verdict == av.OK and r.accepted and not r.flagged
    assert r.path == dest


@needs_ffmpeg
def test_validate_renames_by_sniffed_bytes(tmp_path):
    """WAV bytes saved as .mp3 are renamed before the verdict is recorded. The result's
    path is the new name."""
    dest = tmp_path / "clips" / "G_s" / "_REFERENCE_G_s_XC4_1.mp3"
    write_wav(dest, amplitude=0.25)
    r = av.validate_saved_audio(dest, clip_id="XC4", source="XC",
                               quarantine_dir=tmp_path / "rejects")
    assert r.accepted
    assert r.path is not None and r.path.suffix == ".wav"
    assert r.path.exists() and not dest.exists()
    assert r.renamed_from == "_REFERENCE_G_s_XC4_1.mp3"


@needs_ffmpeg
def test_validate_never_alters_the_audio(tmp_path):
    """A clipped clip's bytes are unchanged after the gate. The credit line presents the
    audio as the recordist's recording, so it is not normalised."""
    dest = tmp_path / "clips" / "G_s" / "_REFERENCE_G_s_XC5_1.wav"
    write_square_wav(dest)
    before = dest.read_bytes()
    av.validate_saved_audio(dest, clip_id="XC5", source="XC",
                            quarantine_dir=tmp_path / "rejects")
    assert dest.read_bytes() == before


# ---------------------------------------------------------------- the log (DATA)

@needs_ffmpeg
def test_every_verdict_is_logged_as_data(tmp_path):
    """Every fetch writes one check-log row, refused, flagged and clean alike."""
    log = tmp_path / "reference_audio_checks.csv"
    for i, (name, amp, sq) in enumerate(
            [("XC1", 0.0, False), ("XC2", 0.0, True), ("XC3", 0.25, False)], 1):
        dest = tmp_path / "clips" / "G_s" / f"_REFERENCE_G_s_{name}_{i}.wav"
        (write_square_wav(dest) if sq else write_wav(dest, amplitude=amp))
        r = av.validate_saved_audio(dest, clip_id=name, source="XC",
                                    quarantine_dir=tmp_path / "rejects",
                                    scientific_name="Genus species")
        av.append_check_row(log, r)

    import csv
    rows = list(csv.DictReader(log.open(newline="")))
    assert len(rows) == 3
    assert [r["clip_id"] for r in rows] == ["XC1", "XC2", "XC3"]
    assert [r["verdict"] for r in rows] == [av.SILENT, av.CLIPPED, av.OK]
    for r in rows:
        # Each row records the measurement and the rule that produced the verdict.
        assert r["peak_db"] and r["mean_db"] and r["duration_s"]
        assert r["rule"], "the rule that produced the verdict must be recorded"
        assert r["scientific_name"] == "Genus species"
        assert r["source"] == "XC"
        assert r["checked_at"]
    assert rows[0]["accepted"] == "no" and rows[2]["accepted"] == "yes"


@needs_ffmpeg
def test_log_header_written_once(tmp_path):
    log = tmp_path / "checks.csv"
    for i in (1, 2):
        dest = tmp_path / "clips" / "G_s" / f"_REFERENCE_G_s_X{i}_{i}.wav"
        write_wav(dest, amplitude=0.25)
        av.append_check_row(log, av.validate_saved_audio(
            dest, clip_id=f"X{i}", source="XC", quarantine_dir=tmp_path / "rejects"))
    lines = log.read_text().strip().splitlines()
    assert len(lines) == 3
    assert lines[0].startswith("checked_at")


def test_unmeasured_file_is_logged_not_dropped(tmp_path):
    """A clip with no measurement (ffmpeg missing or the file unreadable) is kept. Its log
    row has verdict `unmeasured` and the error in `note`."""
    dest = tmp_path / "clips" / "G_s" / "_REFERENCE_G_s_XC9_1.mp3"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(b"\xff\xfb\x90\x64" + b"\x00" * 512)   # sniffs mp3, decodes to nothing
    r = av.validate_saved_audio(dest, clip_id="XC9", source="XC",
                                quarantine_dir=tmp_path / "rejects",
                                measure=lambda p: av.Levels(error="ffmpeg not found"))
    assert r.verdict == av.UNMEASURED
    assert r.accepted, "we do not refuse on a failure to measure"
    log = tmp_path / "checks.csv"
    av.append_check_row(log, r)
    import csv
    row = next(iter(csv.DictReader(log.open(newline=""))))
    assert row["verdict"] == av.UNMEASURED and row["note"]


# ---------------------------------- the path of an accepted clip

@needs_ffmpeg
def test_accepted_paths_are_the_clips_left_in_the_folder(tmp_path):
    """Three clips, the middle one silent."""
    folder = tmp_path / "clips" / "birds" / "Genus_species"
    quarantine = tmp_path / "reference-rejects" / "birds"
    results = []
    for i, (cid, amp) in enumerate([("XC1", 0.25), ("XC2", 0.0), ("XC3", 0.3)], 1):
        outp = folder / f"_REFERENCE_Genus_species_{cid}_{i}.wav"
        write_wav(outp, amplitude=amp)
        results.append(av.validate_saved_audio(
            outp, clip_id=cid, source="XC", scientific_name="Genus species",
            profile="birds", quarantine_dir=quarantine))

    assert [r.accepted for r in results] == [True, False, True]
    kept = [r.path.name for r in results if r.accepted and r.path is not None]
    assert kept == sorted(p.name for p in folder.glob("_REFERENCE_*"))
    assert (quarantine / "_REFERENCE_Genus_species_XC2_2.wav").exists()


@needs_ffmpeg
def test_renamed_clip_is_credited_under_its_new_name(tmp_path):
    """A clip renamed by byte sniffing is credited under the name it has on disk."""
    folder = tmp_path / "clips" / "birds" / "Genus_species"
    outp = folder / "_REFERENCE_Genus_species_XC7_1.mp3"      # WAV bytes, .mp3 name
    write_wav(outp, amplitude=0.25)
    chk = av.validate_saved_audio(outp, clip_id="XC7", source="XC",
                                  quarantine_dir=tmp_path / "rejects")
    assert chk.path is not None
    assert chk.path.name in {p.name for p in folder.glob("_REFERENCE_*")}
    assert chk.path.name.endswith(".wav")


def test_peak_str_marks_an_unmeasured_peak(tmp_path):
    """An absent peak measurement prints as `?`."""
    assert av.peak_str(av.CheckResult(levels=av.Levels(peak_db=-3.25))) == "-3.2"
    assert av.peak_str(av.CheckResult(levels=av.Levels())) == "?"
    assert av.peak_str(av.CheckResult()) == "?"


@needs_ffmpeg
def test_summarise_names_every_outcome(tmp_path):
    results = []
    for _i, (cid, amp, sq, name) in enumerate(
            [("A", 0.0, False, "a.wav"), ("B", 0.0, True, "b.wav"),
             ("C", 0.25, False, "c.wav"), ("D", 0.25, False, "d.mp3")], 1):
        dest = tmp_path / "clips" / name
        (write_square_wav(dest) if sq else write_wav(dest, amplitude=amp))
        results.append(av.validate_saved_audio(dest, clip_id=cid, source="XC",
                                               quarantine_dir=tmp_path / "rejects"))
    line = av.summarise(results)
    assert "4 clip(s) checked" in line
    assert "1 REFUSED silent" in line
    assert "1 clipped (kept, flagged)" in line
    assert "1 renamed by header" in line


def test_summarise_gives_the_cause_of_an_unmeasured_clip(tmp_path):
    dest = tmp_path / "clips" / "a.wav"
    write_wav(dest, amplitude=0.25)
    r = av.validate_saved_audio(dest, clip_id="A", source="XC",
                                quarantine_dir=tmp_path / "rejects",
                                measure=lambda p: av.Levels(error="ffmpeg not found"))
    assert "1 unmeasured (ffmpeg not found)" in av.summarise([r])
