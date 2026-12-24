#!/usr/bin/env python
"""Detector scoring of candidate reference recordings, for reference_audition.py.

score_targets() runs BirdNET, a custom BirdNET classifier (VicFrogNET) or Perch over a
batch of files and returns each file's scored windows as (start, end, confidence,
scientific name). Perch runs in-process through perch_infer, the others through
birdnet_analyzer.analyze.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

FFPROBE = shutil.which("ffprobe") or "ffprobe"

# The classifier value for Perch, which config.PROFILES['perch'] carries in place of a
# model path. score_targets() sends it to the in-process runner.
PERCH = "perch"


def audio_duration(path: Path) -> float | None:
    """Duration in seconds via ffprobe, or None if it can't be read."""
    try:
        out = subprocess.check_output(
            [FFPROBE, "-v", "error", "-show_entries", "format=duration",
             "-of", "default=nokey=1:noprint_wrappers=1", str(path)],
            stderr=subprocess.DEVNULL)
        return float(out.strip())
    except (subprocess.CalledProcessError, ValueError, OSError):
        return None


def _analyze(indir: Path, outdir: Path, classifier: str | None) -> None:
    """Run the BirdNET analyzer over *indir* at min_conf 0, writing CSVs to *outdir*.
    *classifier* is a custom classifier path, or None for the BirdNET 2.4 model. No location
    filter: a reference recording can come from anywhere."""
    cmd = [sys.executable, "-m", "birdnet_analyzer.analyze", str(indir),
           "--output", str(outdir), "--rtype", "csv", "--split_tables", "--min_conf", "0.0",
           "--n_workers", str(min(4, os.cpu_count() or 1))]
    if classifier:
        cmd += ["--classifier", str(classifier)]
    else:
        cmd += ["--birdnet", "2.4"]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                   text=True, encoding="utf-8")


def _parse_windows(csv_path: Path) -> list[tuple[float, float, float, str]]:
    """All (start_s, end_s, confidence, scientific_name) rows from one analyzer CSV."""
    import csv as _csv
    out: list[tuple[float, float, float, str]] = []
    with csv_path.open(newline="", encoding="utf-8") as fh:
        for r in _csv.DictReader(fh):
            try:
                out.append((float(r["Start (s)"]), float(r["End (s)"]),
                            float(r["Confidence"]), r.get("Scientific name", "")))
            except (KeyError, ValueError):
                continue
    return out


def _perch_model():
    """Perch 2.0 from perch_infer.load_model(). The import is here, so a Perch that fails
    to load is caught by _score_perch()."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import perch_infer
    return perch_infer.load_model()


def _score_perch(files: list[tuple[Path, str]]
                 ) -> dict[Path, list[tuple[float, float, float, str]]]:
    """Perch windows for each file's target species only, in 5 s frames. A file gets []
    when Perch has no class for its species, cannot decode it, or it is shorter than 5 s.
    Returns {} when the model cannot load."""
    if not files:
        return {}
    try:
        model = _perch_model()
    except Exception as e:                      # the model fails to load: leave the batch unscored
        print(f"     Perch unavailable ({type(e).__name__}: {e}) — "
              f"{len(files)} clip(s) left unscored")
        return {}
    classes = set(getattr(model, "classes", ()))
    out: dict[Path, list[tuple[float, float, float, str]]] = {}
    for src, sci in files:
        if sci not in classes:
            out[src] = []                       # Perch has no class for this species
            continue
        try:
            df = model.predict([str(src)], activation_layer="sigmoid", num_workers=0,
                               batch_size=16, progress_bar=False, final_clip=None)
        except Exception as e:
            print(f"     Perch could not score {src.name}: {type(e).__name__}: {e}")
            out[src] = []
            continue
        rows: list[tuple[float, float, float, str]] = []
        if df is not None and len(df):
            for (_f, start, end), conf in df[sci].items():
                rows.append((float(start), float(end), float(conf), sci))
        out[src] = rows
    return out


def score_targets(files: list[tuple[Path, str]], classifier: str | None
                  ) -> dict[Path, list[tuple[float, float, float, str]]]:
    """The scored windows for each of *files*, from one detector run over the batch. BirdNET
    windows cover every species it reports, Perch's only the target. Returns {} when the
    run fails, which the caller reads as unscored."""
    if not files:
        return {}
    if classifier == PERCH:
        return _score_perch(files)
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        indir, outdir = tmp / "in", tmp / "out"
        indir.mkdir()
        outdir.mkdir()
        # The index prefix keeps two files of the same name apart, and its stem finds each
        # file's results CSV.
        staged: dict[Path, Path] = {}
        for i, (src, _sci) in enumerate(files):
            dst = indir / f"{i:04d}_{src.name}"
            shutil.copy2(src, dst)
            staged[src] = dst
        try:
            _analyze(indir, outdir, classifier)
        except subprocess.CalledProcessError as e:
            last = (e.stderr or "").strip().splitlines()[-1:] or ["no output"]
            print(f"[reference_scoring] {detector_label(classifier)} failed "
                  f"(exit {e.returncode}): {last[0]}", file=sys.stderr)
            return {}
        result: dict[Path, list[tuple[float, float, float, str]]] = {}
        for src, _sci in files:
            stem = staged[src].stem
            hits = sorted(outdir.glob(f"{stem}.*results.csv"))
            result[src] = _parse_windows(hits[0]) if hits else []
        return result


def detector_label(classifier) -> str:
    """The display name for *classifier*: BirdNET for None, Perch for PERCH, otherwise the
    model file's stem."""
    if classifier == PERCH:
        return "Perch"
    if not classifier:
        return "BirdNET"
    return Path(str(classifier)).stem or str(classifier)
