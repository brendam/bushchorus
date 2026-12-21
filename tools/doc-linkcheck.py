#!/usr/bin/env python
"""Check the relative links and anchors of the Markdown files that ship.

Run from the repository root. A link fails when its target is missing, is export-ignored,
or names a heading the target does not have. Exits 1 on any failure.
"""
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path.cwd()


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], capture_output=True, text=True, check=True).stdout


def shipped_docs() -> list[str]:
    """The tracked Markdown files that are not export-ignored."""
    return sorted(p for p in _git("ls-files", "*.md").split() if not export_ignored(p))


def export_ignored(path: str) -> bool:
    """Whether *path* or a folder above it carries the export-ignore attribute."""
    candidates = [path] + [str(p) for p in Path(path).parents if str(p) != "."]
    out = _git("check-attr", "export-ignore", "--", *candidates)
    return any(line.strip().endswith(": set") for line in out.splitlines())


def slug(heading: str) -> str:
    """The anchor GitHub gives a heading."""
    heading = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", heading)
    heading = heading.strip().lower().replace("`", "")
    return re.sub(r"[^\w\- ]", "", heading).replace(" ", "-")


def anchors(path: Path) -> set[str]:
    """Every heading anchor in *path*; a repeated heading gets `-1`, `-2` as on GitHub."""
    found, seen, fenced = set(), {}, False
    for line in path.read_text().splitlines():
        if line.lstrip().startswith("```"):
            fenced = not fenced
        match = None if fenced else re.match(r"#{1,6}\s+(.*?)\s*#*$", line)
        if match:
            s = slug(match.group(1))
            n = seen.get(s, 0)
            seen[s] = n + 1
            found.add(s if n == 0 else f"{s}-{n}")
    return found


def main() -> int:
    docs = shipped_docs()
    problems = 0
    for doc in docs:
        text = re.sub(r"```.*?```", "", Path(doc).read_text(), flags=re.DOTALL)
        for match in re.finditer(r"\[[^\]]*\]\(([^)\s]+)\)", text):
            link = match.group(1)
            if re.match(r"[a-z]+:", link):
                continue
            path, _, fragment = link.partition("#")
            target = (Path(doc).parent / path).resolve() if path else ROOT / doc
            if not target.exists():
                print(f"DEAD     {doc}: {link}")
                problems += 1
                continue
            if not target.is_relative_to(ROOT):
                continue
            if export_ignored(str(target.relative_to(ROOT))):
                print(f"IGNORED  {doc}: {link}")
                problems += 1
            elif fragment and target.suffix == ".md" and fragment not in anchors(target):
                print(f"ANCHOR   {doc}: {link}")
                problems += 1
    print(f"{len(docs)} docs checked, {problems} problems")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
