"""Tests for the clip cache: keys, source lookup, eviction and the ffmpeg cut."""
from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from webapp import clips_cache, settings
from webapp.tests._helpers import LOC_1, LOC_3


def test_clip_key_stable_and_safe():
    k1 = clips_cache.clip_key(LOC_1, "20240912_030750.WAV",
                              39.0, "Acanthiza reguloides")
    k2 = clips_cache.clip_key(LOC_1, "20240912_030750.WAV",
                              39.0004, "Acanthiza reguloides")
    assert k1 == k2                         # start_s is rounded to the millisecond
    assert "/" not in k1 and " " not in k1  # filesystem-safe
    assert k1.endswith("__Acanthiza_reguloides")


def test_cache_path_under_review_dir(review_dir):
    p = clips_cache.cache_path("birds", "Buff-rumped Thornbill",
                               LOC_1, "x.WAV", 1.0, "Acanthiza reguloides")
    assert str(p).startswith(str(settings.CLIP_CACHE_DIR))
    assert p.parent.name == "Buff_rumped_Thornbill"
    assert p.suffix == ".wav"


def test_source_resolution_prefers_nas(tmp_path, monkeypatch, neutral_deployments):
    """The audio mirror (NAS_AUDIO_DIR) is tried before the recordings tree."""
    nas = tmp_path / "nas"
    (nas / "site-a" / "loc-1").mkdir(parents=True)
    nas_wav = nas / "site-a" / "loc-1" / "f.WAV"
    nas_wav.write_bytes(b"nas")
    monkeypatch.setattr(settings, "NAS_AUDIO_DIR", nas)
    monkeypatch.setattr(clips_cache.config, "DATA", tmp_path / "data")
    dep = clips_cache.config.get_deployment(LOC_1)
    local_dir = clips_cache.config.deployment_audio_dir(dep)
    local_dir.mkdir(parents=True)
    (local_dir / "f.WAV").write_bytes(b"local")

    found = clips_cache.find_source_wav(LOC_1, "f.WAV")
    assert found == nas_wav


@pytest.mark.unknown_deployment
def test_source_resolution_returns_none_when_absent(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "NAS_AUDIO_DIR", tmp_path / "nonexistent-nas")
    found = clips_cache.find_source_wav("nope/nowhere", "missing.WAV")
    assert found is None


def test_traversal_filenames_rejected(tmp_path, monkeypatch, neutral_deployments):
    """A file name holding a path separator or `..` returns None."""
    nas = tmp_path / "nas"
    (nas / "site-a" / "loc-1").mkdir(parents=True)
    monkeypatch.setattr(settings, "NAS_AUDIO_DIR", nas)
    # A file outside NAS_AUDIO_DIR.
    (tmp_path / "secret.txt").write_bytes(b"top secret")
    for bad in ("../../../secret.txt", "../../secret.txt", "../secret.txt", "a/b.WAV",
                "..\\secret.txt", "/etc/passwd"):
        assert clips_cache.find_source_wav(LOC_1, bad) is None


def test_is_safe_name():
    assert clips_cache._is_safe_name("20240912_030750.WAV")
    assert not clips_cache._is_safe_name("../x.WAV")
    assert not clips_cache._is_safe_name("a/b.WAV")
    assert not clips_cache._is_safe_name("")


@pytest.mark.unknown_deployment
def test_extract_returns_none_without_source(tmp_path, monkeypatch, review_dir):
    monkeypatch.setattr(settings, "NAS_AUDIO_DIR", tmp_path / "no-nas")
    out = clips_cache.extract_clip(
        profile="birds", common_name="X", deployment_id="nope/nowhere",
        file="missing.WAV", start_s=1.0, end_s=4.0,
        scientific_name="Genus species")
    assert out is None


def test_source_resolution_falls_back_to_the_recordings_tree(
        tmp_path, monkeypatch, neutral_deployments):
    """With no copy under NAS_AUDIO_DIR, the deployment's directory in config.DATA is used."""
    monkeypatch.setattr(settings, "NAS_AUDIO_DIR", tmp_path / "no-nas")
    data = tmp_path / "data"
    monkeypatch.setattr(clips_cache.config, "DATA", data)
    dep = clips_cache.config.get_deployment(LOC_1)
    local_dir = clips_cache.config.deployment_audio_dir(dep)
    local_dir.mkdir(parents=True)
    wav = local_dir / "f.WAV"
    wav.write_bytes(b"local")
    found = clips_cache.find_source_wav(LOC_1, "f.WAV")
    assert found == wav


@pytest.mark.unknown_deployment
def test_source_resolution_rglob_last_resort_for_unknown_deployment(tmp_path, monkeypatch):
    """An unregistered deployment id falls back to a filename search of all of config.DATA."""
    monkeypatch.setattr(settings, "NAS_AUDIO_DIR", tmp_path / "no-nas")
    data = tmp_path / "data"
    deep = data / "some" / "where"
    deep.mkdir(parents=True)
    (deep / "g.WAV").write_bytes(b"x")
    monkeypatch.setattr(clips_cache.config, "DATA", data)
    found = clips_cache.find_source_wav("nope/nowhere", "g.WAV")
    assert found is not None and found.name == "g.WAV"


def test_known_deployment_does_not_borrow_another_deployments_wav(
        tmp_path, monkeypatch, neutral_deployments):
    """A registered deployment's filename search stays inside its own audio directory."""
    monkeypatch.setattr(settings, "NAS_AUDIO_DIR", tmp_path / "no-nas")
    data = tmp_path / "data"
    monkeypatch.setattr(clips_cache.config, "DATA", data)
    loc3 = clips_cache.config.get_deployment(LOC_3)
    hdir = clips_cache.config.deployment_audio_dir(loc3)
    hdir.mkdir(parents=True)
    (hdir / "shared.WAV").write_bytes(b"loc3")
    # shared.WAV is under config.DATA, so a whole-tree search would return it.
    assert clips_cache.find_source_wav(LOC_1, "shared.WAV") is None


@pytest.mark.unknown_deployment
def test_filename_search_takes_the_name_literally_and_stays_in_the_tree(
        tmp_path, monkeypatch, neutral_deployments):
    monkeypatch.setattr(settings, "NAS_AUDIO_DIR", tmp_path / "no-nas")
    data = tmp_path / "data"
    monkeypatch.setattr(clips_cache.config, "DATA", data)
    loc1 = clips_cache.config.get_deployment(LOC_1)
    nested = clips_cache.config.deployment_audio_dir(loc1) / "sub"
    nested.mkdir(parents=True)
    (nested / "own.WAV").write_bytes(b"loc1")
    outside = tmp_path / "outside.WAV"
    outside.write_bytes(b"elsewhere")
    (nested / "link.WAV").symlink_to(outside)
    assert clips_cache.find_source_wav(LOC_1, "*.WAV") is None
    assert clips_cache.find_source_wav(LOC_1, "link.WAV") is None
    assert clips_cache.find_source_wav("nope/nowhere", "o[w]n.WAV") is None
    assert clips_cache.find_source_wav("nope/nowhere", "link.WAV") is None


def test_known_deployment_finds_nested_own_wav(tmp_path, monkeypatch, neutral_deployments):
    monkeypatch.setattr(settings, "NAS_AUDIO_DIR", tmp_path / "no-nas")
    data = tmp_path / "data"
    monkeypatch.setattr(clips_cache.config, "DATA", data)
    loc1 = clips_cache.config.get_deployment(LOC_1)
    nested = clips_cache.config.deployment_audio_dir(loc1) / "sub"
    nested.mkdir(parents=True)
    wav = nested / "own.WAV"
    wav.write_bytes(b"loc1")
    assert clips_cache.find_source_wav(LOC_1, "own.WAV") == wav


def _wav(dir_: Path, name: str, size: int, atime: float) -> Path:
    dir_.mkdir(parents=True, exist_ok=True)
    p = dir_ / name
    p.write_bytes(b"\0" * size)
    import os
    os.utime(p, (atime, atime))     # evict_lru() evicts by st_atime, oldest first
    return p


def test_cache_size_mb_sums_cached_wavs(review_dir):
    settings.CLIP_CACHE_DIR.mkdir(parents=True)
    _wav(settings.CLIP_CACHE_DIR / "birds", "a.wav", 600_000, 1000)
    _wav(settings.CLIP_CACHE_DIR / "birds", "b.wav", 400_000, 2000)
    assert clips_cache.cache_size_mb() == pytest.approx(1_000_000 / (1024 * 1024))


def test_evict_lru_removes_oldest_over_cap(review_dir):
    d = settings.CLIP_CACHE_DIR / "birds"
    old = _wav(d, "old.wav", 500_000, 1000)
    mid = _wav(d, "mid.wav", 500_000, 2000)
    new = _wav(d, "new.wav", 500_000, 3000)
    # 1,500,000 bytes is 1.43 MiB, over cap_mb=1. Evicting the oldest brings it under.
    removed = clips_cache.evict_lru(cap_mb=1)
    assert removed == 1
    assert not old.exists() and mid.exists() and new.exists()


def test_evict_lru_never_evicts_kept_clips(review_dir):
    d = settings.CLIP_CACHE_DIR / "birds"
    old = _wav(d, "old.wav", 500_000, 1000)
    mid = _wav(d, "mid.wav", 500_000, 2000)
    new = _wav(d, "new.wav", 500_000, 3000)
    newest = _wav(d, "newest.wav", 500_000, 4000)
    # The four hold 1.91 MiB. Evicting mid and new, the oldest two not kept, brings it under.
    removed = clips_cache.evict_lru(keep={old}, cap_mb=1)
    assert removed == 2
    assert old.exists() and not mid.exists() and not new.exists() and newest.exists()


def test_evict_lru_noop_under_cap(review_dir):
    _wav(settings.CLIP_CACHE_DIR / "birds", "a.wav", 100_000, 1000)
    assert clips_cache.evict_lru(cap_mb=1) == 0


# --- extract_clip: the ffmpeg cut ---------------------------------------------
# A fake ffmpeg logs its arguments. One test runs the real ffmpeg when it is installed.

_HAVE_FFMPEG = bool(shutil.which("ffmpeg"))
needs_ffmpeg = pytest.mark.skipif(not _HAVE_FFMPEG, reason="ffmpeg missing")


def _fake_ffmpeg(tmp_path: Path, rc: int = 0) -> tuple[Path, Path]:
    """A fake ffmpeg script that writes its arguments, one per line, to the returned log.
    A non-zero *rc* is its exit status. Otherwise it writes `RIFFfake` to its last argument."""
    log = tmp_path / "ffmpeg-argv.txt"
    script = tmp_path / "fake-ffmpeg"
    body = "#!/bin/sh\n" f"printf '%s\\n' \"$@\" > '{log}'\n"
    body += f"exit {rc}\n" if rc else "for last; do :; done\nprintf 'RIFFfake' > \"$last\"\n"
    script.write_text(body)
    script.chmod(0o755)
    return script, log


def _plant_source(tmp_path: Path, monkeypatch, name="20240912_030750.WAV") -> Path:
    nas = tmp_path / "nas"
    d = nas / "site-a" / "loc-1"
    d.mkdir(parents=True)
    src = d / name
    src.write_bytes(b"RIFFsrc")
    monkeypatch.setattr(settings, "NAS_AUDIO_DIR", nas)
    return src


def _cut(*, profile: str = "birds", common_name: str = "X",
         deployment_id: str = LOC_1,
         file: str = "20240912_030750.WAV", start_s: float = 39.0,
         end_s: float = 42.0, scientific_name: str = "Genus species",
         pad_s: float | None = None, force: bool = False):
    """extract_clip() with defaults naming the source _plant_source() writes."""
    return clips_cache.extract_clip(
        profile=profile, common_name=common_name, deployment_id=deployment_id,
        file=file, start_s=start_s, end_s=end_s,
        scientific_name=scientific_name, pad_s=pad_s, force=force)


def test_extract_cuts_with_input_seek_and_pad(
        tmp_path, monkeypatch, review_dir, neutral_deployments):
    src = _plant_source(tmp_path, monkeypatch)
    ffmpeg, log = _fake_ffmpeg(tmp_path)
    monkeypatch.setattr(settings, "FFMPEG", str(ffmpeg))
    monkeypatch.setattr(settings, "CLIP_PAD_S", 1.0)

    out = _cut()
    assert out is not None

    expected = clips_cache.cache_path("birds", "X", LOC_1,
                                      "20240912_030750.WAV", 39.0, "Genus species")
    assert out == expected and out.exists()
    assert list(out.parent.iterdir()) == [out]            # renamed into place
    argv = log.read_text().splitlines()
    assert argv[argv.index("-ss") + 1] == "38.000"        # start - pad
    assert argv[argv.index("-t") + 1] == "5.000"          # (end - start) + 2*pad
    assert argv.index("-ss") < argv.index("-i")           # -ss before -i seeks the input
    assert argv[argv.index("-i") + 1] == str(src)
    temp = Path(argv[-1])                                 # writes the temp, not the final
    assert temp.parent == out.parent and temp.name.endswith(".tmp.wav")


def test_extract_clamps_start_at_zero_and_honours_pad_override(
        tmp_path, monkeypatch, review_dir, neutral_deployments):
    _plant_source(tmp_path, monkeypatch)
    ffmpeg, log = _fake_ffmpeg(tmp_path)
    monkeypatch.setattr(settings, "FFMPEG", str(ffmpeg))
    monkeypatch.setattr(settings, "CLIP_PAD_S", 1.0)

    assert _cut(start_s=0.5, end_s=3.5, pad_s=2.0) is not None

    argv = log.read_text().splitlines()
    assert argv[argv.index("-ss") + 1] == "0.000"         # max(0, 0.5 - 2.0)
    assert argv[argv.index("-t") + 1] == "7.000"          # 3.0 + 2*2.0


def test_extract_raises_and_leaves_no_temp_when_ffmpeg_fails(
        tmp_path, monkeypatch, review_dir, neutral_deployments):
    _plant_source(tmp_path, monkeypatch)
    ffmpeg, _ = _fake_ffmpeg(tmp_path, rc=1)
    monkeypatch.setattr(settings, "FFMPEG", str(ffmpeg))

    with pytest.raises(clips_cache.ClipCutError):
        _cut()

    expected = clips_cache.cache_path("birds", "X", LOC_1,
                                      "20240912_030750.WAV", 39.0, "Genus species")
    assert not expected.exists()
    assert list(expected.parent.glob("*")) == []          # nothing half-written


def test_extract_two_requests_cutting_one_clip_at_once(
        tmp_path, monkeypatch, review_dir, neutral_deployments):
    _plant_source(tmp_path, monkeypatch)
    temps = []

    def second_request_during_the_first(argv):
        temps.append(argv[-1])
        Path(argv[-1]).write_bytes(b"RIFFfake")
        if len(temps) == 1:
            _cut()
        return 0

    monkeypatch.setattr(clips_cache.subprocess, "call", second_request_during_the_first)

    out = _cut()

    assert out is not None and out.read_bytes() == b"RIFFfake"
    assert len(set(temps)) == 2
    assert list(out.parent.iterdir()) == [out]


def test_extract_raises_when_ffmpeg_is_not_installed(
        tmp_path, monkeypatch, review_dir, neutral_deployments):
    _plant_source(tmp_path, monkeypatch)
    monkeypatch.setattr(settings, "FFMPEG", str(tmp_path / "no-ffmpeg"))

    with pytest.raises(clips_cache.ClipCutError):
        _cut()


def test_extract_cache_hit_skips_ffmpeg_unless_forced(
        tmp_path, monkeypatch, review_dir, neutral_deployments):
    _plant_source(tmp_path, monkeypatch)
    ffmpeg, log = _fake_ffmpeg(tmp_path)
    monkeypatch.setattr(settings, "FFMPEG", str(ffmpeg))
    cached = clips_cache.cache_path("birds", "X", LOC_1,
                                    "20240912_030750.WAV", 39.0, "Genus species")
    cached.parent.mkdir(parents=True)
    cached.write_bytes(b"RIFFold")

    assert _cut() == cached
    assert not log.exists()                               # ffmpeg never ran
    assert cached.read_bytes() == b"RIFFold"

    assert _cut(force=True) == cached
    assert log.exists()                                   # re-cut
    assert cached.read_bytes() == b"RIFFfake"


@needs_ffmpeg
def test_extract_real_ffmpeg_yields_padded_duration(
        tmp_path, monkeypatch, review_dir, neutral_deployments):
    """A 3 s window with CLIP_PAD_S 1.0 cuts 5 s of audio."""
    import subprocess
    import wave
    nas = tmp_path / "nas"
    d = nas / "site-a" / "loc-1"
    d.mkdir(parents=True)
    src = d / "tone.WAV"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                    "sine=frequency=1000:duration=10", str(src)], check=True)
    monkeypatch.setattr(settings, "NAS_AUDIO_DIR", nas)
    monkeypatch.setattr(settings, "FFMPEG", "ffmpeg")
    monkeypatch.setattr(settings, "CLIP_PAD_S", 1.0)

    out = _cut(file="tone.WAV", start_s=3.0, end_s=6.0)

    assert out is not None and out.exists()
    with wave.open(str(out)) as w:
        assert w.getnframes() / w.getframerate() == pytest.approx(5.0, abs=0.05)


def test_source_resolution_without_a_nas_root(tmp_path, monkeypatch, neutral_deployments):
    """With NAS_AUDIO_DIR None, the lookup goes straight to the recordings tree."""
    monkeypatch.setattr(settings, "NAS_AUDIO_DIR", None)
    local = tmp_path / "site-a" / "loc-1"
    local.mkdir(parents=True)
    (local / "f.WAV").write_bytes(b"local")
    monkeypatch.setattr(clips_cache.config, "DATA", tmp_path)
    monkeypatch.setattr(clips_cache.config, "deployment_audio_dir", lambda dep: local)

    assert clips_cache.find_source_wav(LOC_1, "f.WAV") == local / "f.WAV"
    assert clips_cache.find_source_wav(LOC_1, "gone.WAV") is None


def test_extract_evicts_over_the_cap_and_keeps_the_new_clip(
        tmp_path, monkeypatch, review_dir, neutral_deployments):
    _plant_source(tmp_path, monkeypatch)
    ffmpeg, _log = _fake_ffmpeg(tmp_path)
    monkeypatch.setattr(settings, "FFMPEG", str(ffmpeg))
    monkeypatch.setattr(settings, "CLIP_CACHE_CAP_MB", 1)
    d = settings.CLIP_CACHE_DIR / "birds"
    old = _wav(d, "old.wav", 800_000, 1000)
    mid = _wav(d, "mid.wav", 800_000, 2000)

    out = _cut()

    assert out is not None and out.exists()
    assert not old.exists() and mid.exists()


def test_evict_lru_leaves_a_cut_in_progress(review_dir):
    d = settings.CLIP_CACHE_DIR / "birds"
    tmp = _wav(d, "a.tmp.wav", 2_000_000, 1000)
    assert clips_cache.evict_lru(cap_mb=1) == 0
    assert tmp.exists()
