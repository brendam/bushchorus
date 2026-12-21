"""
Each reviewer's most recent request and save, held in memory: touch() records them and
snapshot() reports them. The record starts empty when the server starts, and uptime_s
says how far back it can see. Health probes and static assets are not recorded. A save
is any write to /api/.
"""
from __future__ import annotations

import threading
import time

_IGNORED_PREFIXES = ("/healthz", "/static/", "/favicon")
_WRITE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})

_lock = threading.Lock()
_seen: dict[str, dict] = {}
_started = time.time()


def reset(now: float | None = None) -> None:
    global _started
    with _lock:
        _seen.clear()
        _started = time.time() if now is None else now


def touch(reviewer_id: str, display: str, path: str, method: str,
          now: float | None = None) -> None:
    if path.startswith(_IGNORED_PREFIXES):
        return
    t = time.time() if now is None else now
    with _lock:
        row = _seen.setdefault(reviewer_id, {"display": display, "last_request": t,
                                             "last_save": None, "last_path": path})
        row["display"] = display
        row["last_request"] = t
        row["last_path"] = path
        if method.upper() in _WRITE_METHODS and path.startswith("/api/"):
            row["last_save"] = t


def snapshot(now: float | None = None) -> dict:
    t = time.time() if now is None else now
    with _lock:
        rows = [{
            "reviewer_id": rid,
            "display": r["display"],
            "seconds_since_request": int(t - r["last_request"]),
            "seconds_since_save": (None if r["last_save"] is None
                                   else int(t - r["last_save"])),
            "last_path": r["last_path"],
        } for rid, r in _seen.items()]
        uptime = int(t - _started)
    rows.sort(key=lambda r: r["seconds_since_request"])
    return {"uptime_s": max(uptime, 0), "reviewers": rows}
