#!/usr/bin/env python
"""Package the web app's Docker build context as webapp/deploy/build.tar.gz and ship it.

The archive holds webapp/Dockerfile at its root, where Portainer's image build from an
upload looks for it, the pipeline files in CONTEXT_FILES, webapp/ less its tests/ and
deploy/ directories, and webapp/_version.txt with the build version. Two builds of one
commit produce the same bytes.

Unless --no-ship is given, build.tar.gz, compose.yml and docs/review-app-synology-nas-deploy.md are
copied to the deploy directory (--nas-dir, default $BUSHCHORUS_NAS_DEPLOY).
"""
from __future__ import annotations

import argparse
import gzip
import io
import os
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

DEPLOY_DIR = Path(__file__).resolve().parent   # bushchorus/webapp/deploy
WEBAPP_DIR = DEPLOY_DIR.parent                  # bushchorus/webapp
DOCS_DIR = WEBAPP_DIR.parent.parent / "docs"   # the NAS guide ships beside the stack file
BIRDNET_DIR = WEBAPP_DIR.parent                 # bushchorus  (= build context root)

# The app's own version helper. bushchorus/ goes on sys.path so the import resolves when
# this file runs as a script.
if str(BIRDNET_DIR) not in sys.path:
    sys.path.insert(0, str(BIRDNET_DIR))
import config  # noqa: E402  (the pipeline's config.py, for the local/ root)
from webapp.version import archive_version, git_version  # noqa: E402

# This installation's own files come from here (BUSHCHORUS_LOCAL_DIR) and are stored under
# local/ in the archive, where the image's root is.
LOCAL_DIR = config.LOCAL


def default_nas_dir() -> Path:
    """The deploy directory named by BUSHCHORUS_NAS_DEPLOY. Exits when the variable is unset."""
    env = os.environ.get("BUSHCHORUS_NAS_DEPLOY")
    if not env:
        sys.exit("BUSHCHORUS_NAS_DEPLOY is unset: set it to the deploy bundle "
                 "directory on the NAS share, or pass --nas-dir, or --no-ship.")
    return Path(env)

# Files from outside webapp/ that the image needs, relative to bushchorus/. Each needs a
# COPY line in webapp/Dockerfile, and a models/ file a `!` line in .dockerignore.
CONTEXT_FILES = [
    "config.py", "deployments.example.toml", "references.py", "scripts/metrics.py",
    "scripts/am_meta.py",
    "models/perch/common_overrides.csv",
    "models/perch/synonyms.csv",
    "local/README.md",      # keeps local/ in the context for the Dockerfile's COPY of it
]
# Site-written files the app reads when present, relative to LOCAL_DIR and stored under
# local/; a checkout without them builds a bundle without them. Each needs a `!` line in
# .dockerignore.
OPTIONAL_CONTEXT_FILES = [
    "models/perch/advisories.csv",
    "deployments.local.toml",
    "models/perch/species_class.csv",
    "models/perch/species_common.csv",
    "webapp/templates/site/known-traps.html",
]

# What _included() leaves out of webapp/. A directory name matches at any depth, and
# "deploy" keeps this folder and its tarball out.
EXCLUDE_DIRS = {"__pycache__", "tests", "deploy", ".pytest_cache"}
# A SQLite store under webapp/ stays out of the image.
EXCLUDE_SUFFIXES = {".pyc", ".sqlite", ".sqlite-wal", ".sqlite-shm"}
# build_tarball() adds webapp/_version.txt from the git version in place of any copy on disk.
EXCLUDE_NAMES = {".DS_Store", "_version.txt"}


def source_date_epoch() -> int:
    """The mtime for every archive member: SOURCE_DATE_EPOCH when set, else HEAD's commit
    time. Uncommitted changes leave it unchanged. The version string marks them."""
    env = os.environ.get("SOURCE_DATE_EPOCH")
    if env:
        try:
            return int(env)
        except ValueError:
            sys.exit(f"SOURCE_DATE_EPOCH is not an integer: {env!r}")
    try:
        out = subprocess.run(
            ["git", "log", "-1", "--format=%ct"],
            cwd=BIRDNET_DIR, capture_output=True, text=True, encoding="utf-8", timeout=3,
            check=True,
        ).stdout.strip()
        return int(out)
    except (OSError, ValueError, subprocess.SubprocessError):
        return 0


def _normalise(info: tarfile.TarInfo, when: int) -> tarfile.TarInfo:
    """Tar filter that makes a member's owner, mtime and mode independent of the build host."""
    info.uid = info.gid = 0
    info.uname = info.gname = ""
    info.mtime = when
    info.mode = 0o755 if info.isdir() else 0o644
    return info


def _included(rel: Path) -> bool:
    return (
        not any(part in EXCLUDE_DIRS for part in rel.parts)
        and rel.suffix not in EXCLUDE_SUFFIXES
        and rel.name not in EXCLUDE_NAMES
    )


def build_tarball(dest: Path) -> None:
    dockerfile = WEBAPP_DIR / "Dockerfile"
    if not dockerfile.exists():
        sys.exit(f"Dockerfile not found at {dockerfile}")

    # (source path, name in the archive), in a fixed order.
    members: list[tuple[Path, str]] = [(dockerfile, "Dockerfile")]
    for rel in CONTEXT_FILES:
        src = BIRDNET_DIR / rel
        if not src.exists():
            sys.exit(f"Expected context file missing: {src}")
        members.append((src, rel))
    optional = [(LOCAL_DIR / rel, f"local/{rel}") for rel in OPTIONAL_CONTEXT_FILES
                if (LOCAL_DIR / rel).exists()]
    members.extend(optional)
    for src in sorted(WEBAPP_DIR.rglob("*")):
        rel = src.relative_to(BIRDNET_DIR)
        if src.is_file() and _included(rel):
            members.append((src, str(rel)))

    # The version, marked dirty only for uncommitted changes to files the archive holds.
    # An optional file outside the checkout is not git's to report.
    dirty_paths = [*CONTEXT_FILES,
                   *(str(src.relative_to(BIRDNET_DIR)) for src, _ in optional
                     if src.is_relative_to(BIRDNET_DIR)),
                   "webapp", ":!webapp/tests", ":!webapp/deploy"]
    version = archive_version() or git_version(cwd=BIRDNET_DIR, paths=dirty_paths) or "unknown"

    # gzip's filename and mtime header fields stay empty so the archive is reproducible.
    when = source_date_epoch()
    dest.parent.mkdir(parents=True, exist_ok=True)
    with open(dest, "wb") as raw:
        with gzip.GzipFile(filename="", mode="wb", mtime=0, fileobj=raw) as gz:
            with tarfile.open(fileobj=gz, mode="w") as tar:
                for src, arcname in members:
                    tar.add(src, arcname=arcname,
                            filter=lambda info: _normalise(info, when))
                _add_bytes(tar, "webapp/_version.txt",
                           (version + "\n").encode(), when)
    print(f"built {dest.name}  ({dest.stat().st_size:,} bytes, "
          f"{len(members) + 1} entries, version {version})")


def _add_bytes(tar: tarfile.TarFile, arcname: str, data: bytes, when: int) -> None:
    info = tarfile.TarInfo(arcname)
    info.size = len(data)
    tar.addfile(_normalise(info, when), io.BytesIO(data))


def ship(nas_dir: Path, tarball: Path) -> None:
    # A missing parent of nas_dir is taken as an unmounted share, and the copy is skipped.
    if not nas_dir.parent.exists():
        print(f"NAS not mounted ({nas_dir.parent} missing) — skipped copy.")
        print(f"Local bundle files are in {DEPLOY_DIR}.")
        return
    nas_dir.mkdir(parents=True, exist_ok=True)
    for f in (tarball, DEPLOY_DIR / "compose.yml", DOCS_DIR / "review-app-synology-nas-deploy.md"):
        # shutil.copy2 would also copy macOS file flags, which an SMB share rejects.
        shutil.copy(f, nas_dir / f.name)
        print(f"shipped -> {nas_dir / f.name}")


def main() -> None:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--nas-dir", type=Path, default=None,
                    help="NAS bundle directory to ship to "
                         "(default: $BUSHCHORUS_NAS_DEPLOY)")
    ap.add_argument("--no-ship", action="store_true",
                    help="build the local tarball only; don't copy to the NAS")
    args = ap.parse_args()

    tarball = DEPLOY_DIR / "build.tar.gz"
    build_tarball(tarball)
    if args.no_ship:
        print("--no-ship: built local bundle only.")
        return
    ship(args.nas_dir or default_nas_dir(), tarball)


if __name__ == "__main__":
    main()
