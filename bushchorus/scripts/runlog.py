"""Logging and performance records for long pipeline runs.

setup_logging() sends the root logger to a new timestamped file in logs/ and to stdout.
log_perf() appends a timing row to logs/perf.csv. Other modules log through
logging.getLogger(__name__), and only an entry point calls setup_logging().
console_log() copies everything a run prints to a file in logs/.
"""
from __future__ import annotations

import contextlib
import csv
import io
import logging
import sys
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
LOG_DIR = REPO / "logs"

# Per-run timings, appended by log_perf(). The header is written only when the file is
# created, so a change to PERF_FIELDS needs a new perf.csv.
PERF_LOG = LOG_DIR / "perf.csv"
PERF_FIELDS = ["start", "end", "elapsed_s", "profile", "deployment",
               "files_analysed", "files_per_hr", "rc"]

_LOG_FORMAT = "%(asctime)s %(levelname)-7s %(message)s"
_DATE_FORMAT = "%Y-%m-%d %H:%M:%S"


def fmt_hms(seconds: float) -> str:
    """Elapsed seconds as `1h02m03s` (always hours-minutes-seconds, zero-padded)."""
    s = int(seconds)
    return f"{s // 3600:d}h{(s % 3600) // 60:02d}m{s % 60:02d}s"


def count_results(out_dir: Path) -> int:
    """How many per-file result CSVs exist in a deployment's output dir (0 if none)."""
    return sum(1 for _ in out_dir.glob("*.results.csv")) if out_dir.exists() else 0


def log_perf(row: dict, perf_log: Path | None = None) -> None:
    """Append one perf row, writing the CSV header iff the file is new."""
    perf_log = perf_log or PERF_LOG
    perf_log.parent.mkdir(parents=True, exist_ok=True)
    new = not perf_log.exists()
    with perf_log.open("a", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=PERF_FIELDS)
        if new:
            w.writeheader()
        w.writerow(row)


def setup_logging(profile: str, dep_ids: list[str], when: datetime | None = None,
                  log_dir: Path | None = None) -> Path:
    """Send INFO logging to a new timestamped file in *log_dir* and to stdout. Returns the
    file's path."""
    when = when or datetime.now()
    log_dir = log_dir or LOG_DIR
    log_dir.mkdir(parents=True, exist_ok=True)

    slug = dep_ids[0].replace("/", "_") if len(dep_ids) == 1 else "batch"
    path = log_dir / f"{profile}_{slug}_{when:%Y%m%d-%H%M%S}.log"

    fmt = logging.Formatter(_LOG_FORMAT, _DATE_FORMAT)
    file_h = logging.FileHandler(path, encoding="utf-8")
    file_h.setFormatter(fmt)
    console_h = logging.StreamHandler(sys.stdout)
    console_h.setFormatter(fmt)

    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.handlers = [file_h, console_h]   # replaces earlier handlers, so a second call adds none
    return path


class Tee:
    """A text stream that writes to the console stream and to an open log file. A line the
    console redraws with carriage returns, as a progress bar does, reaches the log once, in
    its last state."""

    def __init__(self, console, log):
        self.console, self.log = console, log
        self._line = ""          # the log's unfinished line

    @staticmethod
    def _last_state(line: str) -> str:
        return line.rstrip("\r").rsplit("\r", 1)[-1]

    def write(self, text: str) -> int:
        self.console.write(text)
        *done, self._line = (self._line + text).split("\n")
        for line in done:
            self.log.write(self._last_state(line) + "\n")
        # Keeps the last redraw and a trailing carriage return, which the next write overwrites.
        kept = self._last_state(self._line)
        self._line = kept + ("\r" if self._line.endswith("\r") else "")
        return len(text)

    def finish(self) -> None:
        """Write the unfinished line to the log."""
        if self._last_state(self._line):
            self.log.write(self._last_state(self._line) + "\n")
        self._line = ""

    def flush(self) -> None:
        self.console.flush()
        self.log.flush()

    def isatty(self) -> bool:
        return self.console.isatty()


@contextlib.contextmanager
def console_log(name: str, when: datetime | None = None):
    """Copy stdout and stderr to a new timestamped file in LOG_DIR for the length of the
    block, and yield the file's path."""
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    path = LOG_DIR / f"{name}_{when or datetime.now():%Y%m%d-%H%M%S}.log"
    out, err = sys.stdout, sys.stderr
    if isinstance(out, io.TextIOWrapper):
        out.reconfigure(errors="replace")
    with path.open("w", encoding="utf-8") as log:
        tees = Tee(out, log), Tee(err, log)
        sys.stdout, sys.stderr = tees
        try:
            yield path
        finally:
            sys.stdout, sys.stderr = out, err
            for tee in tees:
                tee.finish()
