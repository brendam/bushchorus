"""Thinning of the nightly verdict database snapshots in the backup folder (settings.BACKUP_DIR).

Only files named reviews-<YYYY-MM-DD>.sqlite are thinned. A snapshot younger than NIGHTLY_DAYS is
kept for each day, one younger than WEEKLY_DAYS for each ISO week, and an older one for each
calendar month.

Run `python -m webapp.thin_snapshots` from the bushchorus/ directory to list the snapshots it
would remove. Add `--apply` to remove them.
"""
from __future__ import annotations

import argparse
import re
import sys
from datetime import date
from pathlib import Path

from webapp import settings

NIGHTLY = re.compile(r"reviews-(\d{4}-\d{2}-\d{2})\.sqlite")
NIGHTLY_DAYS = 30
WEEKLY_DAYS = 182


def plan(names: list[str], today: date) -> tuple[list[str], list[str]]:
    """The nightly snapshot names to keep and to remove as of *today*.

    The earliest snapshot in each day, week or month slot is kept. Other names are in neither list.
    """
    dated = []
    for name in names:
        m = NIGHTLY.fullmatch(name)
        if not m:
            continue
        try:
            dated.append((date.fromisoformat(m[1]), name))
        except ValueError:
            continue
    keep, remove, taken = [], [], set()
    for day, name in sorted(dated):
        age = (today - day).days
        if age < NIGHTLY_DAYS:
            slot = ("night", day)
        elif age < WEEKLY_DAYS:
            slot = ("week", *day.isocalendar()[:2])
        else:
            slot = ("month", day.year, day.month)
        if slot in taken:
            remove.append(name)
        else:
            taken.add(slot)
            keep.append(name)
    return keep, remove


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="List the nightly snapshots the thinning rule would remove, or remove them.")
    ap.add_argument("--dir", type=Path, default=settings.BACKUP_DIR,
                    help="the snapshot folder (default: BUSHCHORUS_BACKUP_DIR)")
    ap.add_argument("--apply", action="store_true",
                    help="remove the snapshots; without it they are only listed")
    args = ap.parse_args(argv)
    names = [p.name for p in args.dir.iterdir() if p.is_file()]
    keep, remove = plan(names, date.today())
    for name in remove:
        if args.apply:
            (args.dir / name).unlink()
        print(("removed " if args.apply else "would remove ") + name)
    print(f"{len(keep)} nightly snapshots kept, "
          f"{len(remove)} {'removed' if args.apply else 'to remove'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
