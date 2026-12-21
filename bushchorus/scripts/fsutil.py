"""Atomic whole-file writes for the pipeline scripts."""
from __future__ import annotations

import json
import os
from pathlib import Path


def atomic_write(path, data: str | bytes, *, suffix: str = ".part") -> None:
    """Write *data* to *path* through a temp file `<name><suffix>` and os.replace().
    The temp file stays in the target's directory: os.replace is atomic only within
    one filesystem."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + suffix)
    try:
        if isinstance(data, str):
            tmp.write_text(data, encoding="utf-8")
        else:
            tmp.write_bytes(data)
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def atomic_write_json(path, payload, *, indent: int = 1) -> None:
    """Serialise *payload* as JSON and write it with atomic_write().

    indent=1 is the format the stored raw API bodies were written with."""
    atomic_write(path, json.dumps(payload, indent=indent), suffix=".part")
