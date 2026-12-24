"""AudioMoth recording metadata: the UTC offset from a WAV's comment and the start time
from its filename.

An AudioMoth filename is wall-clock time in the device's configured UTC offset. The
`Recorded at` comment in the WAV header records that offset.
Start times are returned as aware datetimes in the deployment's time zone.
Filenames from other sources are local wall-clock time and take the zone without a shift.
"""
from __future__ import annotations

import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo


def _as_zone(local_tz) -> ZoneInfo:
    """Accept either a ZoneInfo or an IANA name string."""
    return local_tz if isinstance(local_tz, ZoneInfo) else ZoneInfo(local_tz)

_COMMENT_RE = re.compile(rb"Recorded at .*?\.")
_PARSE_RE = re.compile(
    r"Recorded at (\d{2}):(\d{2}):(\d{2}) (\d{2})/(\d{2})/(\d{4}) "
    r"\(UTC(?:([+-])(\d+)(?::(\d{2}))?)?\)")

_offset_cache: dict[str, float] = {}


def read_comment(path: Path, nbytes: int = 1500) -> str | None:
    """The AudioMoth `Recorded at …` comment from a WAV header, or None when the first
    *nbytes* hold none."""
    with open(path, "rb") as f:
        head = f.read(nbytes)
    m = _COMMENT_RE.search(head)
    return m.group(0).decode("latin1") if m else None


def parse_comment(comment: str):
    """The recording start as an aware datetime in the comment's UTC offset, and that
    offset in hours. (None, None) for a comment that fails to parse."""
    m = _PARSE_RE.search(comment)
    if not m:
        return None, None
    hh, mm, ss, dd, mo, yy, sign, offhours, offmins = m.groups()
    offh = int(offhours or 0)
    if offmins and int(offmins):
        offh += int(offmins) / 60
    if sign == "-":
        offh = -offh
    naive = datetime(int(yy), int(mo), int(dd), int(hh), int(mm), int(ss))
    recorded = naive.replace(tzinfo=timezone(timedelta(hours=offh)))
    return recorded, offh


def deployment_offset_hours(audio_dir: Path) -> float:
    """UTC offset in hours of a deployment's filenames, read from the first WAV's comment and
    cached per directory. Falls back to 0 with a stderr warning. For a folder whose WAVs
    differ, use file_offset_hours()."""
    key = str(audio_dir)
    if key in _offset_cache:
        return _offset_cache[key]
    offh: float = 0
    wavs = sorted(p for p in audio_dir.iterdir()
                  if p.is_file() and p.suffix.lower() == ".wav")
    if not wavs:
        print(f"WARNING: {audio_dir}: no WAVs to read a UTC offset from; assuming UTC",
              file=sys.stderr)
    else:
        c = read_comment(wavs[0])
        parsed = parse_comment(c)[1] if c else None
        if parsed is not None:
            offh = parsed
        else:
            why = "no AudioMoth comment" if not c else "could not parse the UTC offset"
            print(f"WARNING: {audio_dir}: {why} in {wavs[0].name}; assuming UTC "
                  f"(timestamps may be wrong)", file=sys.stderr)
    _offset_cache[key] = offh
    return offh


_file_offset_cache: dict[str, float] = {}


def file_offset_hours(wav_path: Path, default: float = 0) -> float:
    """UTC offset in hours of one WAV's filename, read from its own AudioMoth comment and
    cached per path. Falls back to *default*, with a stderr warning, when the file is
    dataless, unreadable or has no parseable comment."""
    key = str(wav_path)
    if key in _file_offset_cache:
        return _file_offset_cache[key]
    offh = default
    try:
        st = wav_path.stat()
        # dataless file: reading it would trigger a download
        if getattr(st, "st_blocks", None) == 0:
            print(f"WARNING: {wav_path.name}: online-only (no local bytes); using offset "
                  f"{default:+g}h (timestamp may be wrong if this folder mixes offsets)",
                  file=sys.stderr)
        else:
            c = read_comment(wav_path)
            parsed = parse_comment(c)[1] if c else None
            if parsed is not None:
                offh = parsed
            else:
                why = "no AudioMoth comment" if not c else "could not parse the UTC offset"
                print(f"WARNING: {wav_path.name}: {why}; using offset {default:+g}h",
                      file=sys.stderr)
    except OSError as e:
        print(f"WARNING: {wav_path.name}: {e}; using offset {default:+g}h", file=sys.stderr)
    _file_offset_cache[key] = offh
    return offh


def parse_filename_naive(name: str) -> datetime | None:
    """Recording start time from a filename or stem, as a naive wall-clock datetime, or None
    when neither shape matches or the digits are not a date. Shapes: `YYYYMMDD_HHMMSS` and
    `YYYY-MM-DD-HHMM`, each with any tail, which covers the `T` AudioMoth adds to an
    amplitude-triggered recording."""
    stem = Path(name).stem
    try:
        if "_" in stem and len(stem.split("_")[0]) == 8:
            d, t = stem.split("_")[0], stem.split("_")[1][:6]
            if len(t) == 6 and t.isdigit():
                return datetime.strptime(d + t, "%Y%m%d%H%M%S")
            return None
        parts = stem.split("-")
        if len(parts) >= 4 and len(parts[3][:4]) == 4 and parts[3][:4].isdigit():
            return datetime.strptime("".join(parts[:3]) + parts[3][:4], "%Y%m%d%H%M")
    except ValueError:
        return None
    return None


def filename_start_time(name: str, offset_hours: float, filename_tz: str,
                        local_tz) -> datetime | None:
    """Start time from a filename as an aware datetime in *local_tz*, or None when the name
    has no timestamp. *filename_tz* is the source's setting: "from-comment" shifts from
    *offset_hours* first, "local" attaches the zone directly."""
    naive = parse_filename_naive(name)
    if naive is None:
        return None
    if filename_tz == "local":
        return attach_local_tz(naive, local_tz)
    return filename_to_local(naive, offset_hours, local_tz)


def filename_to_local(naive_filename_dt: datetime, offset_hours: float,
                      local_tz) -> datetime:
    """Convert a naive filename time written in UTC+*offset_hours* to an aware datetime in
    *local_tz*."""
    aware = naive_filename_dt.replace(tzinfo=timezone(timedelta(hours=offset_hours)))
    return aware.astimezone(_as_zone(local_tz))


def attach_local_tz(naive_filename_dt: datetime, local_tz) -> datetime:
    """Attach *local_tz* to a naive filename time that is already local wall-clock time."""
    return naive_filename_dt.replace(tzinfo=_as_zone(local_tz))
