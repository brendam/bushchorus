#!/usr/bin/env python
"""Perch 2.0 inference over one deployment, run in-process through bioacoustics_model_zoo.

Called by step02_run_birdnet.py for `--profile perch`. Writes one
`<stem>.Perch.results.csv` per WAV into config.raw_out_dir(dep, "perch"), in BirdNET's
result columns (CSV_HEADER), so step03_aggregate.py reads it as it reads BirdNET's.
Confidence is Perch's sigmoid score over 5 s windows, on a different scale from
BirdNET's. Common names come from BirdNET's label list. A class the list lacks, such
as a frog or a mammal, gets its scientific name there, and webapp db.display_name_for()
supplies the name shown.
"""
from __future__ import annotations

import csv
import functools
import logging
import os
import sys
from pathlib import Path
from typing import Any

# Disable XLA auto-JIT and TensorFlow's info and warning logs before TensorFlow is imported.
# load_model() also turns JIT off with tf.config.optimizer.set_jit(False).
os.environ.setdefault("TF_XLA_FLAGS", "--tf_xla_auto_jit=0")
os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "2")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import config

log = logging.getLogger(__name__)

CSV_HEADER = ["Start (s)", "End (s)", "Scientific name", "Common name",
              "Confidence", "File"]


@functools.lru_cache(maxsize=1)
def scientific_to_common() -> dict[str, str]:
    """Scientific-to-common name map from the label file bundled with birdnet_analyzer."""
    import birdnet_analyzer
    pkg = Path(birdnet_analyzer.__file__).parent
    hits = sorted(pkg.glob("checkpoints/**/BirdNET_GLOBAL_*_Labels.txt"))
    mapping: dict[str, str] = {}
    if not hits:
        return mapping
    with hits[0].open() as f:
        for line in f:
            line = line.strip()
            if "_" in line:
                sci, common = line.split("_", 1)
                mapping[sci] = common
    return mapping


def load_allowlist(path: Path | None) -> set[str] | None:
    """Scientific names from an allowlist file, one per line, with `#` starting a
    comment. None, meaning no filter, when *path* is unset, missing or lists no names."""
    if not path or not Path(path).exists():
        return None
    names: set[str] = set()
    with Path(path).open() as f:
        for line in f:
            line = line.split("#", 1)[0].strip()
            if line:
                names.add(line)
    return names or None


def default_tfhub_cache() -> Path:
    """Per-user directory for TensorFlow Hub's model cache, the default for TFHUB_CACHE_DIR."""
    if sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    return base / "tfhub_modules"


@functools.lru_cache(maxsize=1)
def load_model():
    """Perch 2.0 from bioacoustics_model_zoo, set up to run on CPU without XLA JIT. A caller
    that has already imported pandas or bioacoustics_model_zoo blocks at the first inference."""
    # TensorFlow Hub's default cache is in the system temporary directory, which the OS may clear.
    os.environ.setdefault("TFHUB_CACHE_DIR", str(default_tfhub_cache()))
    Path(os.environ["TFHUB_CACHE_DIR"]).mkdir(parents=True, exist_ok=True)
    # TensorFlow must load before pyarrow, which bioacoustics_model_zoo imports. Each bundles
    # Abseil, and with pyarrow's copy loaded first TensorFlow's first inference blocks on a lock.
    import tensorflow as tf  # isort: skip
    import bioacoustics_model_zoo as bmz
    import torch
    # Disable XLA JIT compilation, which hangs the first inference on Apple Silicon.
    tf.config.optimizer.set_jit(False)
    # pyright resolves bmz.Perch2 to the package's MissingTFDependency placeholder.
    m: Any = bmz.Perch2()
    # The CPU device turns off pin_memory in bmz's DataLoader. Pinned memory on MPS hangs
    # on macOS.
    m.device = torch.device("cpu")
    return m


def _wavs_in(folder: Path) -> list[Path]:
    """All WAVs in *folder* (case-insensitive .wav/.WAV), de-duplicated and sorted."""
    seen: dict[str, Path] = {}
    for pat in ("*.wav", "*.WAV"):
        for p in folder.glob(pat):
            seen[p.name] = p
    return [seen[k] for k in sorted(seen)]


def _drop_corrupt(wavs: list[Path]) -> tuple[list[Path], list[Path]]:
    """Split *wavs* into (usable, corrupt), where a corrupt file has 0 bytes. AudioMoth
    writes a 0-byte WAV when a recording fails mid-write."""
    usable: list[Path] = []
    corrupt: list[Path] = []
    for w in wavs:
        (corrupt if w.stat().st_size == 0 else usable).append(w)
    return usable, corrupt


def _result_csv(out: Path, wav: Path) -> Path:
    return out / f"{wav.stem}.Perch.results.csv"


def _write_csv(dest: Path, df, common_names: dict[str, str], min_conf: float,
               wav_path: str) -> int:
    """Write one WAV's detections, a row per window and species at or above *min_conf*.
    The header is written even with no rows, which marks the file done for a re-run.
    The rows go to a `.part` file renamed to *dest* once complete."""
    n = 0
    part = dest.with_name(dest.name + ".part")
    with part.open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(CSV_HEADER)
        if df is not None and len(df):
            species = list(df.columns)
            for (_f, start, end), row in df.iterrows():
                vals = row.values
                for ci, conf in enumerate(vals):
                    if conf >= min_conf:
                        sci = species[ci]
                        w.writerow([round(float(start), 1), round(float(end), 1), sci,
                                    common_names.get(sci, sci), round(float(conf), 4), wav_path])
                        n += 1
    part.replace(dest)
    return n


def run_deployment(dep: dict, min_conf: float, allowlist_path: Path | None = None,
                   batch: int = 16) -> int:
    """Run Perch over one deployment and write a result CSV per WAV. A WAV whose
    result CSV exists is skipped. Returns 0, the step02_run_birdnet.run_deployment()
    contract."""
    folder = config.deployment_audio_dir(dep)
    out = config.raw_out_dir(dep, "perch")
    out.mkdir(parents=True, exist_ok=True)
    log.info("=== [perch] %s ===", dep["id"])
    log.info("audio : %s", folder)
    log.info("out   : %s", out)

    wavs = _wavs_in(folder)
    todo = [w for w in wavs if not _result_csv(out, w).exists()]
    todo, corrupt = _drop_corrupt(todo)
    done = len(wavs) - len(todo) - len(corrupt)
    log.info("files : %d total, %d to analyse (%d already done%s)",
             len(wavs), len(todo), done,
             f", {len(corrupt)} corrupt skipped" if corrupt else "")
    if corrupt:
        log.warning("skipping %d corrupt 0-byte WAV(s): %s",
                    len(corrupt), ", ".join(c.name for c in corrupt))
    if not todo:
        return 0

    allow = load_allowlist(allowlist_path)
    common = scientific_to_common()
    model = load_model()

    # The allowlist as the columns to keep, in model.classes order.
    allow_cols = None
    if allow is not None:
        allow_cols = [c for c in model.classes if c in allow]
        if not allow_cols:
            log.warning("allowlist matched 0 of Perch's %d classes — check name "
                        "spelling; running WITHOUT a filter.", len(model.classes))
            allow_cols = None
        else:
            log.info("allowlist: %d species kept", len(allow_cols))
    else:
        log.info("allowlist: none (all %d species) — output will be very noisy; "
                 "an allowlist for your region is strongly recommended", len(model.classes))
    log.info("min_conf=%s (sigmoid score)  batch=%d", min_conf, batch)

    total_rows = 0
    unreadable: list[Path] = []
    for k, wav in enumerate(todo, 1):
        # One predict() call per file bounds the result frame to one file's windows. Each CSV
        # is on disk before the next file starts. final_clip=None drops the part of a
        # recording left after its last whole window, which opensoundscape 0.13 pads by default.
        try:
            df = model.predict([str(wav)], activation_layer="sigmoid", num_workers=0,
                               batch_size=batch, progress_bar=False, final_clip=None)
        except Exception as e:
            # Any predict() failure skips the file. With no result CSV written, the next run
            # retries it.
            unreadable.append(wav)
            log.warning("skipping unreadable %s: %s: %s",
                        wav.name, type(e).__name__, e)
            continue
        if allow_cols is not None and len(df):
            df = df[allow_cols]
        total_rows += _write_csv(_result_csv(out, wav), df, common, min_conf, str(wav))
        if k % 25 == 0 or k == len(todo):
            log.info("...%d/%d files, %d detections so far", k, len(todo), total_rows)

    if unreadable:
        log.info("%d file(s) could not be decoded and were skipped: %s",
                 len(unreadable), ", ".join(u.name for u in unreadable))
    log.info("done: %d detections written", total_rows)
    return 0
