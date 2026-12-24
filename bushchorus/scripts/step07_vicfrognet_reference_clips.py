#!/usr/bin/env python
"""Install VicFrogNET training clips as reference calls for the frogs profile.

The source is the VicFrogNET training set (Zenodo DOI 10.5281/zenodo.17773400, CC-BY-4.0),
unzipped into models/vicfrognet/training_data/. models/vicfrognet/SOURCE.txt says how
to download it. Species are matched to training folders by common name, because some
VicFrogNET scientific labels join two species ("Litoria ewingii or verreauxii"). The first
--top clips of each species are copied and checked by the same audio gate as step06.

Writes the `_REFERENCE_*` clips and `_REFERENCE_source.txt` into each species folder under
clips/frogs/, and rows into reports/frogs/reference_sources.csv, keeping the rows
step06_reference_calls.py wrote.

Usage:
  python step07_vicfrognet_reference_clips.py                  # detected species, 3 clips each
  python step07_vicfrognet_reference_clips.py --all-species    # all 16, even if undetected
"""
from __future__ import annotations

import argparse
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))   # scripts/, for audio_validate
import audio_validate
import config
from references import (
    AUDIO_EXTS,
    reference_audio,
    safe,
    write_clip_credits,
    write_manifest,
    write_sidecar,
)

PROFILE = "frogs"
ATTRIB = ("VicFrogNET training set (Bell, Edwards, Phan & Malerba, RMIT), "
          "Zenodo DOI 10.5281/zenodo.17773400, CC-BY-4.0")
ZENODO = "https://doi.org/10.5281/zenodo.17773400"


def split_label(label: str) -> tuple[str, str]:
    """A VicFrogNET label '<scientific>_<common>' as (scientific, common); a label with no
    underscore is all common name."""
    sci, _, common = label.partition("_")
    return (sci.strip(), common.strip()) if common else ("", sci.strip())


def index_training(source: Path) -> dict[str, list[Path]]:
    """The training clips under *source*, keyed by the lower-cased common name in each
    folder's label. Noise folders are left out."""
    by_common: dict[str, list[Path]] = {}
    for d in sorted(p for p in source.rglob("*") if p.is_dir()):
        clips = sorted(f for f in d.iterdir()
                       if f.is_file() and f.suffix.lower() in AUDIO_EXTS)
        if not clips:
            continue
        label = d.name
        common = split_label(label)[1]
        if not common or "noise" in label.lower():
            continue
        by_common.setdefault(common.lower(), []).extend(clips)
    return by_common


def target_species(all_species: bool) -> list[tuple[str, str]]:
    """The (scientific, common) pairs to install for: the frogs store's species, or every
    VicFrogNET label when *all_species*."""
    if all_species:
        hits = sorted((config.MODELS / "vicfrognet").glob("**/*_Labels.txt"))
        if not hits:
            sys.exit(f"No VicFrogNET labels file under {config.MODELS / 'vicfrognet'}.")
        labels = hits[0].read_text(encoding="utf-8").splitlines()
        out = []
        for ln in labels:
            sci, com = split_label(ln)
            if sci:
                out.append((sci, com))
        return out
    db = config.db_path(PROFILE)
    if not db.exists():
        print(f"No frog detections to install reference calls for ({db} does not exist). "
              "Either the frog run found no frogs, or it has not run "
              "(python scripts/run_all.py --profiles frogs). "
              "--all-species installs for every VicFrogNET species.")
        sys.exit(0)
    con = sqlite3.connect(db)
    rows = con.execute("SELECT DISTINCT scientific_name, common_name FROM detections "
                       "ORDER BY common_name").fetchall()
    con.close()
    return rows


def install_species(scientific_name: str, common_name: str, clips: list[Path], folder: Path, *,
                    check_log: Path, quarantine: Path, checks: list) -> dict | None:
    """Replace one species' reference clips with the VicFrogNET clips that pass validation.

    Returns None and leaves *folder* unchanged when every clip is refused.
    Each clip's check result is also appended to *checks*."""
    stage = Path(tempfile.mkdtemp(prefix="vicfrognet-"))
    try:
        kept: list[Path] = []
        credits: list[dict] = []
        for i, src in enumerate(clips, 1):
            dst = stage / f"_REFERENCE_{safe(scientific_name)}_VicFrogNET_{i}{src.suffix.lower()}"
            shutil.copyfile(src, dst)
            chk = audio_validate.validate_saved_audio(
                dst, clip_id=f"VicFrogNET_{i}", source="VicFrogNET-train",
                scientific_name=scientific_name, profile=PROFILE, quarantine_dir=quarantine)
            audio_validate.append_check_row(check_log, chk)
            checks.append(chk)
            if not chk.accepted:
                print(f"     (clip {i} REFUSED: {chk.verdict} — {chk.note})")
                continue
            dst = chk.path or dst
            if chk.flagged:
                print(f"     (clip {i} {chk.verdict}, kept for ears: "
                      f"peak {audio_validate.peak_str(chk)} dB)")
            kept.append(dst)
            credits.append({"file": dst.name, "attribution": ATTRIB,
                            "license": "CC-BY-4.0", "record": ZENODO,
                            "source": "VicFrogNET-train"})
        if not kept:
            return None
        folder.mkdir(parents=True, exist_ok=True)
        # Old clips are deleted only after a new clip has passed validation in the staging dir.
        for old in folder.glob("_REFERENCE_*"):
            old.unlink()
        for path in kept:
            shutil.move(str(path), str(folder / path.name))
        n = write_clip_credits(folder, credits)
        row = {"common_name": common_name, "scientific_name": scientific_name,
               "source": "VicFrogNET-train", "type": "call",
               "region": "SE Australia", "record": ZENODO,
               "license": "CC-BY-4.0", "attribution": ATTRIB,
               "file": kept[0].name, "n_clips": str(n)}
        write_sidecar(folder, row)
        return row
    finally:
        shutil.rmtree(stage, ignore_errors=True)


def main():
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", type=Path,
                    default=config.MODELS / "vicfrognet" / "training_data",
                    help="unzipped VicFrogNET training_data directory")
    ap.add_argument("--top", type=int, default=3, help="reference clips per species")
    ap.add_argument("--all-species", action="store_true",
                    help="install for all 16 VicFrogNET species, not just detected ones")
    args = ap.parse_args()

    if not args.source.exists():
        sys.exit(f"training data not found at {args.source}\n"
                 f"Download Training_data_with_700noise.zip from Zenodo and unzip it "
                 f"there (see models/vicfrognet/SOURCE.txt).")

    by_common = index_training(args.source)
    print(f"indexed {len(by_common)} species folders under {args.source}")

    species = target_species(args.all_species)
    clips_root = config.clips_dir(PROFILE)
    # The audio gate's check log and quarantine, shared with step06_reference_calls.py.
    check_log = config.reports_dir(PROFILE) / audio_validate.CHECK_LOG_NAME
    quarantine = config.LOCAL / audio_validate.QUARANTINE_DIRNAME / PROFILE
    checks: list = []

    manifest: list[dict] = []
    skipped: set[str] = set()
    got, missing = 0, 0

    for sci, common in species:
        # Training clips are looked up by common name. The species folder is the one
        # references.species_folder() gives.
        folder = clips_root / safe(sci)
        clips = by_common.get(common.lower())
        if not clips:
            # A reference already in the folder stays, and write_manifest() keeps its row.
            if folder.exists() and reference_audio(folder):
                skipped.add(sci)
                print(f"  ~ {common:30} no training clips — keeping existing reference")
            else:
                print(f"  ✗ {common:30} no training clips found")
                missing += 1
            continue
        row = install_species(sci, common, clips[:args.top], folder,
                              check_log=check_log, quarantine=quarantine, checks=checks)
        if row is None:
            print(f"  ✗ {common:30} every training clip refused by the audio check")
            if folder.exists() and reference_audio(folder):
                skipped.add(sci)
            missing += 1
            continue
        manifest.append(row)
        print(f"  ✓ {common:30} {row['n_clips']} clips")
        got += 1

    out = config.reports_dir(PROFILE) / "reference_sources.csv"
    n = write_manifest(out, manifest, skipped, clips_root)
    if n:
        print(f"\nwrote attribution for {n} species to {out}")
    print(f"\ninstalled references for {got} species, missing {missing}")
    if checks:
        print(audio_validate.summarise(checks) + f" -> {check_log}")


if __name__ == "__main__":
    main()
