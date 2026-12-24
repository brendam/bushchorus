"""Quality gate the reference-audio fetchers run on each downloaded clip.

validate_saved_audio() renames the file to match its container bytes, measures its peak
level with ffmpeg, and gives it a verdict. Only a silent clip is refused and moved to the
quarantine folder. A clipped clip is kept and flagged, and an unmeasured clip is kept. Each
judgement is one row in the check log (CHECK_LOG_NAME), with the rule that produced it.

The gate never alters a clip's audio: the credit line presents it as the recordist's recording.
"""
from __future__ import annotations

import csv
import datetime as _dt
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

FFMPEG = shutil.which("ffmpeg") or "ffmpeg"
FFPROBE = shutil.which("ffprobe") or "ffprobe"

# ---- verdict thresholds, and the rule string logged with each verdict ----------------
SILENCE_FLOOR_DB = -50.0        # peak dBFS below this is silent
CLIP_CEILING_DB = -0.1          # peak dBFS at or above this is clipped

SILENT = "silent"
CLIPPED = "clipped"
OK = "ok"
UNMEASURED = "unmeasured"

RULES = {
    SILENT: f"peak_db < {SILENCE_FLOOR_DB:g}",
    CLIPPED: f"peak_db >= {CLIP_CEILING_DB:g}",
    OK: f"{SILENCE_FLOOR_DB:g} <= peak_db < {CLIP_CEILING_DB:g}",
    UNMEASURED: "peak_db not measured",
}

# Subfolder beside the clip that a refused clip is moved into, when the caller passes no
# quarantine_dir.
QUARANTINE_DIRNAME = "reference-rejects"

CHECK_LOG_NAME = "reference_audio_checks.csv"
CHECK_FIELDS = ["checked_at", "profile", "scientific_name", "source", "clip_id",
                "file", "renamed_from", "codec", "duration_s", "mean_db", "peak_db",
                "verdict", "rule", "accepted", "flagged", "note"]


# ------------------------------------------------------------------ byte sniffing

def sniff_extension_from_bytes(head: bytes) -> str | None:
    """The audio container extension that *head* (a file's first bytes) identifies, or
    None when it matches no known signature. Every extension returned must be in
    references.AUDIO_EXTS."""
    if len(head) < 4:
        return None
    if head[:4] == b"RIFF" and head[8:12] == b"WAVE":
        return ".wav"
    if head[:4] == b"fLaC":
        return ".flac"
    if head[:4] == b"OggS":
        return ".ogg"
    if head[4:8] == b"ftyp":
        # Any MPEG-4 brand (ftyp box) is named .m4a, video brands included.
        return ".m4a"
    if head[:3] == b"ID3":
        return ".mp3"
    # Bare MPEG audio frame sync: 11 set bits, then a version/layer that isn't reserved.
    if head[0] == 0xFF and (head[1] & 0xE0) == 0xE0:
        version = (head[1] >> 3) & 0x03
        layer = (head[1] >> 1) & 0x03
        if version != 0x01 and layer != 0x00:
            return ".mp3"
    return None


def sniff_extension(path: Path) -> str | None:
    """`sniff_extension_from_bytes` over the first 32 bytes of *path*."""
    try:
        with Path(path).open("rb") as fh:
            return sniff_extension_from_bytes(fh.read(32))
    except OSError:
        return None


def rename_to_sniffed(path: Path) -> Path:
    """Rename *path* so its extension matches its own bytes, and return the resulting path.
    The path is returned unchanged when the bytes are unidentifiable or a file with the new
    name already exists."""
    path = Path(path)
    ext = sniff_extension(path)
    if ext is None or path.suffix.lower() == ext:
        return path
    target = path.with_suffix(ext)
    if target.exists():
        return path
    path.rename(target)
    return target


# ------------------------------------------------------------------ measurement

@dataclass
class Levels:
    """One clip's measured levels. A measurement that could not be taken is None."""
    peak_db: float | None = None
    mean_db: float | None = None
    duration_s: float | None = None
    codec: str | None = None
    error: str = ""


_MEAN_RE = re.compile(r"mean_volume:\s*(-?\d+(?:\.\d+)?) dB")
_MAX_RE = re.compile(r"max_volume:\s*(-?\d+(?:\.\d+)?) dB")


def measure(path: Path, *, timeout: int = 120) -> Levels:
    """Peak and mean dBFS from ffmpeg volumedetect, and duration and codec from ffprobe.
    When the file or ffmpeg is missing, ffmpeg times out, or no audio decodes, `error` is
    set and peak_db is None."""
    path = Path(path)
    lev = Levels()
    if not path.exists():
        lev.error = "file does not exist"
        return lev
    try:
        proc = subprocess.run(
            [FFMPEG, "-nostdin", "-v", "info", "-i", str(path),
             "-af", "volumedetect", "-f", "null", "-"],
            capture_output=True, text=True, encoding="utf-8", timeout=timeout)
    except FileNotFoundError:
        lev.error = f"{FFMPEG} not found"
        return lev
    except subprocess.TimeoutExpired:
        lev.error = "ffmpeg timed out"
        return lev
    err = proc.stderr or ""
    m_mean = _MEAN_RE.search(err)
    m_max = _MAX_RE.search(err)
    if m_mean:
        lev.mean_db = float(m_mean.group(1))
    if m_max:
        lev.peak_db = float(m_max.group(1))
    if lev.peak_db is None:
        # volumedetect prints nothing when there was no decodable audio.
        lev.error = "no volumedetect output (undecodable audio?)"
    lev.duration_s, lev.codec = _probe(path, timeout=timeout)
    return lev


def _probe(path: Path, *, timeout: int = 60) -> tuple[float | None, str | None]:
    """Container duration and first audio stream's codec name from ffprobe. Either is None
    when ffprobe fails or leaves it out."""
    try:
        out = subprocess.check_output(
            [FFPROBE, "-v", "error", "-select_streams", "a:0", "-show_entries",
             "format=duration:stream=codec_name",
             "-of", "default=nokey=1:noprint_wrappers=1", str(path)],
            stderr=subprocess.DEVNULL, text=True, encoding="utf-8", timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return None, None
    dur: float | None = None
    codec: str | None = None
    for line in (ln.strip() for ln in out.splitlines() if ln.strip()):
        try:
            dur = float(line)
        except ValueError:
            codec = codec or line
    return dur, codec


# ------------------------------------------------------------------ verdicts

def verdict(peak_db: float | None) -> str:
    """Verdict from the peak: UNMEASURED when there is none, else SILENT, CLIPPED or OK."""
    if peak_db is None:
        return UNMEASURED
    if peak_db < SILENCE_FLOOR_DB:
        return SILENT
    if peak_db >= CLIP_CEILING_DB:
        return CLIPPED
    return OK


def is_refused(v: str) -> bool:
    """Whether a verdict keeps the clip out of the reference set."""
    return v == SILENT


# ------------------------------------------------------------------ the gate

@dataclass
class CheckResult:
    """The judgement on one fetched clip, written as one row of the check log."""
    clip_id: str = ""
    source: str = ""
    scientific_name: str = ""
    profile: str = ""
    path: Path | None = None            # where the file ended up (quarantine if refused)
    original_name: str = ""
    renamed_from: str = ""              # set only when byte-sniffing changed the name
    levels: Levels | None = None
    verdict: str = UNMEASURED
    accepted: bool = True               # may it enter the reference set?
    flagged: bool = False               # kept, for a listening check
    note: str = ""

    @property
    def rule(self) -> str:
        return RULES.get(self.verdict, "")


def validate_saved_audio(path: Path, *, clip_id: str = "", source: str = "",
                         scientific_name: str = "", profile: str = "",
                         quarantine_dir: Path | None = None,
                         measure: Callable[[Path], Levels] = measure) -> CheckResult:
    """Rename one newly saved clip to match its bytes, measure it and give a verdict. The caller
    writes the log row with append_check_row(). A refused clip is moved to *quarantine_dir*
    (default QUARANTINE_DIRNAME beside the file). Credit `result.path`, and only when `accepted`."""
    path = Path(path)
    res = CheckResult(clip_id=clip_id, source=source, scientific_name=scientific_name,
                      profile=profile, original_name=path.name)
    if not path.exists():
        res.verdict = UNMEASURED
        res.accepted = False
        res.note = "file missing after download"
        res.levels = Levels(error=res.note)
        return res

    renamed = rename_to_sniffed(path)
    if renamed != path:
        res.renamed_from = path.name
        res.note = (f"saved as {path.suffix} but the bytes are "
                    f"{renamed.suffix} — renamed by header")
    res.path = renamed

    lev = measure(renamed)
    res.levels = lev
    res.verdict = verdict(lev.peak_db)
    res.accepted = not is_refused(res.verdict)
    res.flagged = res.verdict == CLIPPED
    if res.verdict == UNMEASURED and lev.error:
        res.note = "; ".join(x for x in (res.note, lev.error) if x)

    if not res.accepted:
        qdir = Path(quarantine_dir) if quarantine_dir is not None else \
            renamed.parent / QUARANTINE_DIRNAME
        res.path = _quarantine(renamed, qdir)
        res.note = "; ".join(x for x in (res.note, f"refused ({res.rule}), moved to "
                                                   f"{res.path}") if x)
    return res


def _quarantine(path: Path, qdir: Path) -> Path:
    """Move *path* into *qdir* and return the new path. A taken name gets a __N suffix."""
    qdir = Path(qdir)
    qdir.mkdir(parents=True, exist_ok=True)
    dest = qdir / path.name
    n = 1
    while dest.exists():
        dest = qdir / f"{path.stem}__{n}{path.suffix}"
        n += 1
    # shutil.move, since the quarantine folder can be on a different volume from the clip.
    shutil.move(str(path), str(dest))
    return dest


# ------------------------------------------------------------------ the check log

def _fmt(v, spec: str = "") -> str:
    if v is None:
        return ""
    return format(v, spec) if spec else str(v)


def check_row(res: CheckResult) -> dict:
    """One CheckResult as a check-log row. The keys must match CHECK_FIELDS, the
    append_check_row() DictWriter's fieldnames."""
    lev = res.levels or Levels()
    return {
        "checked_at": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
        "profile": res.profile,
        "scientific_name": res.scientific_name,
        "source": res.source,
        "clip_id": res.clip_id,
        "file": res.path.name if res.path else res.original_name,
        "renamed_from": res.renamed_from,
        "codec": lev.codec or "",
        "duration_s": _fmt(lev.duration_s, ".3f"),
        "mean_db": _fmt(lev.mean_db, ".1f"),
        "peak_db": _fmt(lev.peak_db, ".1f"),
        "verdict": res.verdict,
        "rule": res.rule,
        "accepted": "yes" if res.accepted else "no",
        "flagged": "yes" if res.flagged else "no",
        "note": res.note,
    }


def append_check_row(log_path: Path, res: CheckResult) -> None:
    """Append one row to the check log, writing the header when the file is new or empty."""
    log_path = Path(log_path)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    new = not log_path.exists() or log_path.stat().st_size == 0
    with log_path.open("a", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=CHECK_FIELDS)
        if new:
            w.writeheader()
        w.writerow(check_row(res))


def peak_str(res: CheckResult) -> str:
    """The peak for a console line, to one decimal, or `?` when it was not measured."""
    lev = res.levels
    if lev is None or lev.peak_db is None:
        return "?"
    return f"{lev.peak_db:.1f}"


def summarise(results: list[CheckResult]) -> str:
    """One-line tally of a batch of checks for the fetcher's console, naming only non-zero
    counts."""
    n = len(results)
    silent = sum(1 for r in results if r.verdict == SILENT)
    clipped = sum(1 for r in results if r.verdict == CLIPPED)
    unmeas = sum(1 for r in results if r.verdict == UNMEASURED)
    renamed = sum(1 for r in results if r.renamed_from)
    bits = [f"{n} clip(s) checked"]
    if silent:
        bits.append(f"{silent} REFUSED silent")
    if clipped:
        bits.append(f"{clipped} clipped (kept, flagged)")
    if unmeas:
        causes = sorted({r.levels.error for r in results
                         if r.verdict == UNMEASURED and r.levels and r.levels.error})
        bits.append(f"{unmeas} unmeasured" + (f" ({'; '.join(causes)})" if causes else ""))
    if renamed:
        bits.append(f"{renamed} renamed by header")
    return "audio check: " + ", ".join(bits)
