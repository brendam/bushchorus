"""
storage.py — where each deployment's audio is: on local disk, and on the NAS audio
mirror (settings.NAS_AUDIO_DIR).

This module reports. Removing audio from local disk is the operator's manual step
(OFFLOAD_HINT). A file the sync client has removed is dataless, its logical size kept
and its disk blocks gone, which is how `state` is read. `on_nas` is a tri-state: True
mirrored, False absent, None when the mirror could not be read (unconfigured, or a
share mounted by another account), reported as `nas-unknown` and never folded into
False. Also here: the sign-off feed behind /api/storage/signed-off and its client.
"""
from __future__ import annotations

from pathlib import Path

from . import db, reviews, settings

config = settings.config

_BLOCK = 512                      # st_blocks unit (bytes)
_DATALESS_RATIO = 0.10            # on-disk / logical bytes below this reads as online-only


def _probe_dir(d: Path | None) -> bool | None:
    """Is *d* a directory: True, False, or None when unconfigured or unreadable (an SMB
    share mounted by another macOS account raises EACCES on the mount point)."""
    if d is None:
        return None
    try:
        return d.is_dir()
    except OSError:
        return None


def _dir_stats(d: Path) -> tuple[int, int, int]:
    """File count, logical bytes and on-disk bytes for the WAVs under *d*."""
    n = logical = on_disk = 0
    try:
        if not d.exists():
            return 0, 0, 0
    except OSError:
        return 0, 0, 0
    try:
        for p in d.iterdir():
            if p.is_file() and p.suffix.lower() == ".wav":
                st = p.stat()
                n += 1
                logical += st.st_size
                blocks = getattr(st, "st_blocks", None)
                on_disk += st.st_size if blocks is None else blocks * _BLOCK
    except OSError:
        return 0, 0, 0
    return n, logical, on_disk


def _nas_file_count(nas: Path) -> int:
    """WAV count for *nas* from one directory listing, without a stat per file."""
    try:
        return sum(1 for p in nas.iterdir() if p.suffix.lower() == ".wav")
    except OSError:
        return 0


def deployment_storage(dep: dict, profile_targets: dict[str, int],
                       reviewed: dict[str, int]) -> dict:
    """Storage state and review progress for one deployment."""
    dep_id = dep["id"]
    local = config.deployment_audio_dir(dep)
    local_visible = _probe_dir(local) is True     # None (unreadable) counts as not visible
    n, logical, on_disk = _dir_stats(local) if local_visible else (0, 0, 0)

    on_nas: bool | None = False
    nas_count = 0
    # The mirror is probed for every deployment whatever dep["source"] is. Gating on
    # source would report deployments the mirror holds as `missing`.
    root = _probe_dir(settings.NAS_AUDIO_DIR)
    nas_readable = root is not None
    if root is None:
        on_nas = None                             # unconfigured, or present but unreadable
    elif root:
        nas = settings.NAS_AUDIO_DIR / dep["site"] / dep["location"]
        on_nas = _probe_dir(nas)
        if on_nas is None:
            nas_readable = False
        elif on_nas:
            nas_count = _nas_file_count(nas)

    if not local_visible:
        # No local tree here, so the mirror decides the state.
        if on_nas is None:
            state = "nas-unknown"                 # neither copy confirmed
        else:
            state = "on-nas" if on_nas else "missing"
    elif logical and on_disk / logical < _DATALESS_RATIO:
        state = "online-only"
    elif logical and on_disk / logical > 0.9:
        state = "local"
    else:
        state = "partial"

    return {
        "id": dep_id,
        "site": dep["site"],
        "location": dep["location"],
        "source": dep["source"],
        "local_visible": local_visible,
        "file_count": n,
        "logical_mb": round(logical / 1e6, 1),
        "on_disk_mb": round(on_disk / 1e6, 1),
        "state": state,
        "on_nas": on_nas,
        "nas_configured": settings.NAS_AUDIO_DIR is not None,
        "nas_readable": nas_readable,
        "nas_file_count": nas_count,
        "local_path": str(local),
        "review_target": profile_targets.get(dep_id, 0),
        "reviewed": reviewed.get(dep_id, 0),
    }


def deployment_targets(profile: str) -> dict[str, int]:
    """Per-deployment review target: the sum over its species of min(DEFAULT_TOP_N, count).
    Empty when the profile has no detection store."""
    targets: dict[str, int] = {}
    try:
        with db.connect(profile) as con:
            rows = con.execute(
                "SELECT deployment_id, common_name, COUNT(*) n "
                "FROM detections GROUP BY deployment_id, common_name")
            for r in rows:
                targets[r["deployment_id"]] = targets.get(r["deployment_id"], 0) + \
                    min(settings.DEFAULT_TOP_N, r["n"])
    except FileNotFoundError:
        pass
    return targets


def manager_rows(profile: str) -> list[dict]:
    reviewed = reviews.reviewed_count_by_deployment(profile)
    targets = deployment_targets(profile)
    signoffs = reviews.get_signoffs()
    out = []
    for dep in config.DEPLOYMENTS:
        if dep.get("skip"):
            continue
        row = deployment_storage(dep, targets, reviewed)
        so = signoffs.get(dep["id"], {})
        row["signed_off"] = so.get("signed_off", False)
        row["signoff_by"] = so.get("reviewer", "")
        row["signoff_at"] = so.get("updated_at", "")
        out.append(row)
    return out


def signed_off_for_apply() -> list[dict]:
    """Every deployment with a sign-off decision, with its state and mirror presence: the
    payload of /api/storage/signed-off, which the reclaim report reads."""
    signoffs = reviews.get_signoffs()
    out = []
    for dep in config.DEPLOYMENTS:
        if dep.get("skip"):
            continue
        so = signoffs.get(dep["id"])
        if not so:
            continue
        info = deployment_storage(dep, {}, {})
        out.append({
            "deployment_id": dep["id"],
            "signed_off": so["signed_off"],
            "reviewer": so["reviewer"],
            "updated_at": so["updated_at"],
            "on_nas": info["on_nas"],         # null when the NAS is unreadable
            "nas_readable": info["nas_readable"],
            "state": info["state"],
        })
    return out


def reclaimable(decisions: list[dict]) -> dict:
    """The signed-off deployments whose local audio is safe to remove: still holding
    local bytes here and fully mirrored, by WAV-count parity. A signed-off deployment
    that fails a check is listed under `blocked` with the reason. Report only."""
    items: list[dict] = []
    blocked: list[dict] = []
    for d in decisions:
        if not d.get("signed_off"):
            continue
        dep_id = d.get("deployment_id")
        if dep_id is None:
            continue
        dep = config.find_deployment(dep_id)
        if dep is None:
            continue
        info = deployment_storage(dep, {}, {})
        if info["state"] not in ("local", "partial"):
            continue                      # nothing local to remove, or not visible here
        if info["on_nas"] is None and info["nas_configured"]:
            # The mirror could not be read, so its contents are unknown. Reporting "no NAS
            # mirror" would claim an absence that was never checked.
            blocked.append({"deployment_id": dep_id,
                            "reason": "NAS unreadable — cannot confirm a durable "
                                      "copy; remount the share as this user and "
                                      "re-run"})
            continue
        if not info["on_nas"]:
            blocked.append({"deployment_id": dep_id,
                            "reason": "no NAS mirror — removing the local copy "
                                      "would leave no durable copy; mirror it first"})
            continue
        local_n, nas_n = info["file_count"], info["nas_file_count"]
        if nas_n < local_n:
            blocked.append({"deployment_id": dep_id,
                            "reason": f"NAS mirror incomplete ({nas_n:,} of "
                                      f"{local_n:,} files) — copy the rest first"})
            continue
        items.append({"deployment_id": dep_id,
                      "local_path": info["local_path"],
                      "on_disk_mb": info["on_disk_mb"],
                      "file_count": local_n,
                      "nas_file_count": nas_n})
    return {"items": items,
            "blocked": blocked,
            "total_mb": round(sum(i["on_disk_mb"] for i in items), 1)}


def fetch_signoffs(url: str, timeout: int = 15) -> dict:
    """The decoded JSON of GET /api/storage/signed-off at *url*."""
    import json
    import urllib.request
    req = urllib.request.Request(url.rstrip("/") + "/api/storage/signed-off",
                                 headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


OFFLOAD_HINT = ("To remove it from local disk, make the folder online-only in the sync client, "
               "or move it off the machine; sync clients offer no supported command for this, "
               "so it is deliberately a manual step.")
