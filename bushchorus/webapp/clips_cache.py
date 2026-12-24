"""
clips_cache.py — on-demand clip extraction and the clip cache.

A clip is the WAV of one detection window plus CLIP_PAD_S each side, cut with ffmpeg
(input-seek, so only that window of the source is read) into CLIP_CACHE_DIR under a
name built from the clip key. find_source_wav() locates the source: the optional audio
mirror (NAS_AUDIO_DIR) first, then the recordings tree (config.DATA), then a filename
search of that tree. evict_lru() removes the least recently served clips over
CLIP_CACHE_CAP_MB.
"""
from __future__ import annotations

import glob
import os
import secrets
import subprocess
import threading
from pathlib import Path

from . import reviews, settings

config = settings.config

# Held for one evict_lru() pass. Clip requests run on a thread pool.
_evict_lock = threading.Lock()

# settings puts the pipeline directory on sys.path, so pipeline modules import here. safe()
# is the folder token the reference fetchers use, and the cache and asset lookups use it too.
from references import safe  # noqa: E402


def clip_key(deployment_id: str, file: str, start_s: float,
             scientific_name: str) -> str:
    """Stable, filesystem-safe key for one clip (matches the review key parts)."""
    return (f"{safe(deployment_id)}__{safe(file)}__{reviews.start_ms(start_s)}"
            f"__{safe(scientific_name)}")


def cache_path(profile: str, common_name: str, deployment_id: str, file: str,
               start_s: float, scientific_name: str) -> Path:
    """Where a clip is cached."""
    return (settings.CLIP_CACHE_DIR / profile / safe(common_name) /
            f"{clip_key(deployment_id, file, start_s, scientific_name)}.wav")


def _is_safe_name(name: str) -> bool:
    """Whether *name* is a bare filename, with no separators or `..`."""
    return bool(name) and "/" not in name and "\\" not in name \
        and ".." not in Path(name).parts and Path(name).name == name


def _within(candidate: Path, base: Path) -> Path | None:
    """Return the resolved candidate if it lies inside *base*, else None."""
    try:
        c = candidate.resolve()
        b = base.resolve()
    except OSError:
        return None
    return c if (c == b or b in c.parents) else None


def find_source_wav(deployment_id: str, file: str) -> Path | None:
    """Locate one detection's source WAV, or None.

    The audio mirror first (<NAS_AUDIO_DIR>/<site>/<location>/<file>; skipped when
    NAS_AUDIO_DIR is None), then the deployment's directory in the recordings tree
    (config.DATA), then a filename search of that directory, or of the whole tree
    when the deployment id is unknown.
    """
    if not _is_safe_name(file):
        return None

    # Site and location come from the deployment registry.
    dep = config.find_deployment(deployment_id)
    if dep is not None:
        site, loc = dep["site"], dep["location"]
        local = config.deployment_audio_dir(dep) / file
    else:
        site, loc, local = None, None, None

    # 1. Audio mirror.
    if site and settings.NAS_AUDIO_DIR is not None and settings.NAS_AUDIO_DIR.exists():
        nas = settings.NAS_AUDIO_DIR / site / loc / file
        safe = _within(nas, settings.NAS_AUDIO_DIR)
        if safe and safe.exists():
            return safe

    # 2. Recordings tree (config.DATA).
    if local:
        safe = _within(local, config.DATA)
        if safe and safe.exists():
            return safe

    # 3. A filename search: the deployment's own audio directory when the deployment is
    #    known, since AudioMoth filenames repeat across deployments, else the whole tree.
    base = config.deployment_audio_dir(dep) if dep is not None else config.DATA
    for hit in sorted(base.rglob(glob.escape(file))):
        safe = _within(hit, base)
        if safe and safe.exists():
            return safe
    return None


class ClipCutError(RuntimeError):
    """ffmpeg did not start or exited non-zero while cutting a clip."""


def extract_clip(*, profile: str, common_name: str, deployment_id: str,
                 file: str, start_s: float, end_s: float,
                 scientific_name: str, pad_s: float | None = None,
                 force: bool = False) -> Path | None:
    """One detection's clip in the clip cache, cut with ffmpeg when not cached (or when
    *force*). None when the source WAV is not found. Raises ClipCutError when ffmpeg fails."""
    out = cache_path(profile, common_name, deployment_id, file, start_s,
                     scientific_name)
    if out.exists() and not force:
        _touch(out)
        return out

    src = find_source_wav(deployment_id, file)
    if src is None:
        return None

    pad = settings.CLIP_PAD_S if pad_s is None else pad_s
    ss = max(0.0, float(start_s) - pad)
    dur = (float(end_s) - float(start_s)) + 2 * pad
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(f".{secrets.token_hex(4)}.tmp.wav")
    try:
        rc = subprocess.call(
            [settings.FFMPEG, "-v", "error", "-y",
             "-ss", f"{ss:.3f}", "-t", f"{dur:.3f}", "-i", str(src), str(tmp)])
    except OSError as e:
        raise ClipCutError(f"ffmpeg did not start: {e}") from e
    if rc != 0:
        tmp.unlink(missing_ok=True)
        raise ClipCutError(f"ffmpeg exited {rc}")
    os.replace(tmp, out)
    evict_lru(keep={out})
    return out


def cache_size_mb() -> float:
    total = sum(p.stat().st_size for p in settings.CLIP_CACHE_DIR.rglob("*.wav")
                if p.is_file())
    return total / (1024 * 1024)


def evict_lru(keep: set[Path] | None = None,
              cap_mb: int | None = None) -> int:
    """Delete cached clips, least recently served first, until the cache is within
    BUSHCHORUS_CLIP_CACHE_MB, and return the number deleted. Paths in `keep` stay. A call
    made while another pass is running returns 0 without waiting."""
    cap = (settings.CLIP_CACHE_CAP_MB if cap_mb is None else cap_mb) * 1024 * 1024
    keep = keep or set()
    if not _evict_lock.acquire(blocking=False):
        return 0
    try:
        files = []
        total = 0
        for p in settings.CLIP_CACHE_DIR.rglob("*.wav"):
            # A cut extract_clip() is still writing.
            # Deleting it makes that call's os.replace() fail.
            if p.name.endswith(".tmp.wav"):
                continue
            try:
                st = p.stat()
            except OSError:
                continue
            total += st.st_size
            if p not in keep:
                files.append((st.st_atime, st.st_size, p))
        removed = 0
        for _atime, size, p in sorted(files, key=lambda f: f[0]):
            if total <= cap:
                break
            p.unlink(missing_ok=True)
            total -= size
            removed += 1
        return removed
    finally:
        _evict_lock.release()


def _touch(p: Path) -> None:
    """Set a cached clip's access and modification times to now, for evict_lru()."""
    try:
        os.utime(p, None)
    except OSError:
        pass
