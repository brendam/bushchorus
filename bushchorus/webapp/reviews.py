"""
reviews.py — the review store (reviews.sqlite): each reviewer's verdicts on detection clips.

A review is keyed by the clip (profile, deployment_id, file, start_ms, scientific_name)
and reviewer_id. A save upserts `review` and appends to `review_history`. A clip with no
row is not reviewed, and precision is computed from `verdict` alone. init_db() creates
and migrates the store, which needs a native filesystem for SQLite WAL.

Also here: the request's reviewer identity, reviewer-added species (the `human`
detector), deployment sign-offs and reference-clip reports.
"""
from __future__ import annotations

import json
import secrets
import sqlite3
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import TypedDict

from . import settings

# BASELINE_VERSION is the schema version `_SCHEMA` below defines; a new DB is created
# from `_SCHEMA` at that version. SCHEMA_VERSION is the latest version, raised with
# every migration added to _MIGRATIONS.
BASELINE_VERSION = 14
SCHEMA_VERSION = 14
VERDICTS = ("accept", "likely", "uncertain", "reject", "not-reviewed")
VerdictTally = dict[str, int]
# A review row's clip key: (profile, deployment_id, file, start_ms).
# A detection row builds the same key with its detector as the profile.
ReviewKey = tuple[str, str, str, int]
# The help sentence for each verdict, shown on the verdict buttons and the How to review page.
VERDICT_HELP = {
    "accept": "The species named is calling in this clip and you are sure of the ID.",
    "likely": "Sounds right but you are not certain. Still a positive ID, so it counts "
              "with accept.",
    "uncertain": "You cannot say either way. The clip stays open for another listen or "
                 "a second opinion.",
    "reject": "Not this species, or so faint you would be guessing. If you know what it "
              "really is, mark it on the other species listed for this window, or add "
              "it with + add species.",
    "not-reviewed": "Clears your verdict so the clip is unreviewed again. Notes and "
                    "annotations stay.",
}

# Detector id for species a reviewer adds. Detection rows are in
# the human_detection table in reviews.sqlite.
HUMAN_PROFILE = "human"

# The clip_mode rules and row_kind values a saved verdict may carry, checked by
# _validate_serving_context(). clip_mode is stored as <rule> or <rule>:<detector>.
_MODE_RULES = ("top", "bottom", "random", "all")
ROW_KINDS = ("primary", "cospecies", "crossgrid", "human")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS review (
  profile TEXT NOT NULL, deployment_id TEXT NOT NULL, file TEXT NOT NULL,
  start_ms INTEGER NOT NULL, scientific_name TEXT NOT NULL,
  common_name TEXT, confidence REAL,
  verdict TEXT NOT NULL DEFAULT 'not-reviewed'
    CHECK (verdict IN ('accept','likely','uncertain','reject','not-reviewed')),
  reviewer_id TEXT NOT NULL DEFAULT '',
  remarks TEXT,
  updated_at TEXT NOT NULL, clip_path TEXT, clip_mode TEXT, row_kind TEXT,
  draw_params TEXT, heard_span TEXT, annotations TEXT, confirmed_from TEXT,
  PRIMARY KEY (profile, deployment_id, file, start_ms, scientific_name, reviewer_id));

CREATE TABLE IF NOT EXISTS review_history (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  profile TEXT NOT NULL, deployment_id TEXT NOT NULL, file TEXT NOT NULL,
  start_ms INTEGER NOT NULL, scientific_name TEXT NOT NULL,
  verdict TEXT NOT NULL, reviewer_id TEXT NOT NULL,
  remarks TEXT, changed_at TEXT NOT NULL, clip_mode TEXT, row_kind TEXT,
  draw_params TEXT, heard_span TEXT, annotations TEXT, confirmed_from TEXT,
  relisten INTEGER NOT NULL DEFAULT 0);

CREATE TABLE IF NOT EXISTS reviewer (
  reviewer_id TEXT PRIMARY KEY, name TEXT, display_name TEXT,
  email TEXT, inat_username TEXT);

CREATE TABLE IF NOT EXISTS human_detection (
  deployment_id TEXT NOT NULL, file TEXT NOT NULL,
  start_ms INTEGER NOT NULL, scientific_name TEXT NOT NULL,
  common_name TEXT,
  start_s REAL NOT NULL, end_s REAL NOT NULL,
  site TEXT, location TEXT, detection_datetime TEXT,
  source_profile TEXT, source_scientific_name TEXT,
  created_by TEXT NOT NULL, created_at TEXT NOT NULL,
  PRIMARY KEY (deployment_id, file, start_ms, scientific_name));

CREATE TABLE IF NOT EXISTS reference_report (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  scientific_name TEXT NOT NULL, asset_profile TEXT NOT NULL,
  clip_file TEXT NOT NULL, clip_index INTEGER,
  reasons TEXT NOT NULL, comment TEXT,
  reporter_id TEXT NOT NULL, created_at TEXT NOT NULL,
  handled_at TEXT, handled_by TEXT);

CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);

CREATE INDEX IF NOT EXISTS idx_review_dep ON review(profile, deployment_id, verdict);
CREATE INDEX IF NOT EXISTS idx_review_sci ON review(scientific_name, reviewer_id, profile);
CREATE INDEX IF NOT EXISTS idx_hist_key
  ON review_history(profile, deployment_id, file, start_ms, scientific_name, id);
CREATE INDEX IF NOT EXISTS idx_hist_sci ON review_history(scientific_name, reviewer_id, profile);
CREATE INDEX IF NOT EXISTS idx_human_sci ON human_detection(scientific_name);
CREATE INDEX IF NOT EXISTS idx_refreport_sci ON reference_report(scientific_name, handled_at);

-- Per-deployment "signed off / safe to set online-only" decision. This is the
-- CENTRAL record that decouples the decision (made from any LAN device, incl. the
-- NAS) from the execution (the Mac-side reclaim report reads this via the HTTP
-- API). Profile-agnostic: the raw audio dir is shared by birds + frogs.
CREATE TABLE IF NOT EXISTS deployment_signoff (
  deployment_id TEXT PRIMARY KEY,
  signed_off INTEGER NOT NULL DEFAULT 0,   -- 1 = local audio safe to remove from disk
  reviewer TEXT NOT NULL, updated_at TEXT NOT NULL);
"""


def start_ms(start_s: float) -> int:
    return round(float(start_s) * 1000)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# --- Who is reviewing ------------------------------------------------------------
# The identity every read/write defaults to when a caller passes no reviewer_id;
# webapp/identity.py sets it per request, and outside a request it is the settings
# default. A ContextVar so the middleware's value follows the request into FastAPI's
# threadpool, where the sync route handlers run.
@dataclass(frozen=True)
class Reviewer:
    reviewer_id: str
    display_name: str
    verified: bool = False      # True only for an identity proven by Access


CURRENT_REVIEWER: ContextVar[Reviewer | None] = ContextVar("bushchorus_reviewer",
                                                            default=None)


def current_reviewer() -> Reviewer:
    return CURRENT_REVIEWER.get() or Reviewer(settings.REVIEWER_ID, settings.REVIEWER)


# Schema migrations, keyed by TARGET version: _MIGRATIONS[n] upgrades a v(n-1) DB to
# vn. Each runs once, in a transaction, in ascending order, and bumps PRAGMA
# user_version on success. A fresh DB is created at BASELINE_VERSION from `_SCHEMA`
# and then replays any later migrations.
#
# To change the schema: bump SCHEMA_VERSION and add `<new_version>: _fn` here. Never
# edit `_SCHEMA` to alter an existing column — that reaches new DBs only, and diverges
# from any populated one. A migration that touches the clip key (profile,
# deployment_id, file, start_ms, scientific_name) must re-key existing rows.
_MIGRATIONS: dict = {}


def _synonym_rekeys() -> dict[str, str]:
    """Each non-canonical scientific name in synonyms.csv mapped to its canonical name,
    read here directly (db.canonical_sci() reads the same file)."""
    import csv as _csv
    path = settings.config.synonyms_path()
    out: dict[str, str] = {}
    if path.exists():
        with open(path, newline="", encoding="utf-8") as fh:
            reader = _csv.reader(fh)
            next(reader, None)                       # header
            for row in reader:
                if (len(row) >= 2 and row[0] and row[1]
                        and not row[0].lstrip().startswith("#") and row[0] != row[1]):
                    out[row[0]] = row[1]
    return out


def _apply_synonym_rekeys(con) -> int:
    """Re-key verdict rows stored under a synonym to the canonical scientific name
    (synonyms.csv), so a merged species' past verdicts follow it. Runs on every
    init_db; idempotent. Discards non-canonical duplicate rows."""
    moved = 0
    for old, new in _synonym_rekeys().items():
        for tbl in ("review", "review_history", "human_detection"):
            moved += con.execute(
                f"UPDATE OR IGNORE {tbl} SET scientific_name=? WHERE scientific_name=?",
                [new, old]).rowcount
            con.execute(f"DELETE FROM {tbl} WHERE scientific_name=?", [old])
    return moved


def init_db() -> None:
    """Create or migrate the verdict store, leaving it at SCHEMA_VERSION. An older
    store is snapshotted before the first migration; each migration commits with its
    own version bump, so an interrupted run resumes at the last completed one. A
    store newer than this code is refused."""
    settings.ensure_dirs()
    with _connect() as con:
        v = con.execute("PRAGMA user_version").fetchone()[0]

    if v > SCHEMA_VERSION:
        raise RuntimeError(
            f"reviews.sqlite is at schema v{v} but this code only knows "
            f"v{SCHEMA_VERSION}. Refusing to run against a newer DB — update the "
            f"code (downgrades are not supported).")

    fresh = v == 0
    if fresh:
        with _connect() as con:
            con.executescript(_SCHEMA)
            con.execute("INSERT INTO meta (key, value) VALUES ('order_salt', ?)",
                        [secrets.token_hex(8)])
            con.execute(f"PRAGMA user_version = {BASELINE_VERSION}")
        v = BASELINE_VERSION

    if v < SCHEMA_VERSION:
        if not fresh:           # a new DB has nothing to snapshot
            # Microsecond timestamp: VACUUM INTO refuses an existing file.
            ts = datetime.now().strftime("%Y-%m-%dT%H%M%S.%f")
            backup(settings.REVIEW_DIR / f"reviews-premigrate-v{v}-{ts}.sqlite")
        for target in range(v + 1, SCHEMA_VERSION + 1):
            migrate = _MIGRATIONS.get(target)
            if migrate is None:
                raise RuntimeError(
                    f"reviews.sqlite at v{v}: no migration registered for "
                    f"v{target}. Add it to _MIGRATIONS before bumping SCHEMA_VERSION.")
            # transaction(), not _connect(): a step's ALTERs and its user_version bump
            # must roll back together if one crashes midway.
            with transaction() as con:
                migrate(con)
                con.execute(f"PRAGMA user_version = {target}")

    # Synonym re-keys run every start, after the migrations; a no-op once applied.
    with _connect() as con:
        _apply_synonym_rekeys(con)
    ensure_configured_reviewers()


@contextmanager
def _connect():
    con = sqlite3.connect(settings.REVIEWS_DB, timeout=30)
    con.row_factory = sqlite3.Row
    # WAL: concurrent reads while a verdict is being written; safe on native FS only.
    con.execute("PRAGMA journal_mode = WAL")
    con.execute("PRAGMA foreign_keys = ON")
    try:
        yield con
        con.commit()
    finally:
        con.close()


def ping() -> None:
    """Open the review store and run `SELECT 1`, for /healthz."""
    with _connect() as con:
        con.execute("SELECT 1").fetchone()


def order_salt() -> str:
    """The salt every preset order is hashed with, drawn once when the store reached v14.
    It travels with the store, so a copy of it reproduces every order."""
    with _connect() as con:
        row = con.execute("SELECT value FROM meta WHERE key='order_salt'").fetchone()
    if row is None:
        raise RuntimeError("reviews.sqlite has no order salt; run init_db() first")
    return row["value"]


@contextmanager
def _write_on(con):
    """The connection a writer uses: *con* when given, else its own, committed and closed.
    With *con* the commit belongs to the caller's transaction()."""
    if con is not None:
        yield con
    else:
        with _connect() as own:
            yield own


@contextmanager
def transaction():
    """One connection wrapping several writes, so a multi-write endpoint commits or
    rolls back as a unit.

    Pass the yielded connection to the writers as `con=`; any exception rolls back
    every write in the block, including a writer's own ValueError."""
    con = sqlite3.connect(settings.REVIEWS_DB, timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode = WAL")
    con.execute("PRAGMA foreign_keys = ON")
    try:
        # BEGIN explicitly: sqlite3 would otherwise autocommit until the first DML,
        # leaving earlier statements outside the rollback.
        con.execute("BEGIN")
        yield con
        con.commit()
    except BaseException:
        con.rollback()
        raise
    finally:
        con.close()


def _validate_serving_context(clip_mode: str | None, row_kind: str | None) -> None:
    if clip_mode is not None:
        if clip_mode.split(":", 1)[0] not in _MODE_RULES:
            raise ValueError(
                f"invalid clip_mode {clip_mode!r}; rule must be one of {_MODE_RULES}")
    if row_kind is not None and row_kind not in ROW_KINDS:
        raise ValueError(f"invalid row_kind {row_kind!r}; choose from {ROW_KINDS}")


# Upper bound on the encoded length of a stored draw_params, in characters.
_DRAW_PARAMS_MAX_LEN = 4000


def _encode_draw_params(draw_params: dict | None) -> str | None:
    """Validate a draw context (a JSON-serialisable dict) and encode it as compact JSON.
    None passes through."""
    if draw_params is None:
        return None
    if not isinstance(draw_params, dict):
        raise ValueError(
            f"draw_params must be a dict, got {type(draw_params).__name__}")
    try:
        enc = json.dumps(draw_params, separators=(",", ":"), sort_keys=True)
    except (TypeError, ValueError) as e:
        raise ValueError(f"draw_params not JSON-serialisable: {e}") from e
    if len(enc) > _DRAW_PARAMS_MAX_LEN:
        raise ValueError(f"draw_params too large ({len(enc)} > {_DRAW_PARAMS_MAX_LEN})")
    return enc


def _encode_heard_span(heard_span) -> str | None:
    """Validate a heard span ([lo, hi] seconds, lo < hi) and encode it as compact JSON.
    None passes through."""
    if heard_span is None:
        return None
    if (not isinstance(heard_span, (list, tuple)) or len(heard_span) != 2
            or not all(isinstance(x, (int, float)) and not isinstance(x, bool)
                       for x in heard_span)):
        raise ValueError(f"heard_span must be [lo, hi] seconds, got {heard_span!r}")
    lo, hi = float(heard_span[0]), float(heard_span[1])
    if not lo < hi:
        raise ValueError(f"heard_span must have lo < hi, got {heard_span!r}")
    return json.dumps([lo, hi], separators=(",", ":"))


def _encode_annotations(annotations) -> str | None:
    """Validate an annotation set (settings.ANNOTATION_KEYS) and encode it as a sorted
    compact JSON list. None passes through, and an empty list clears the set."""
    if annotations is None:
        return None
    if not isinstance(annotations, (list, tuple, set)):
        raise ValueError(
            f"annotations must be a list of keys, got {type(annotations).__name__}")
    keys = sorted({str(k) for k in annotations})
    bad = [k for k in keys if k not in settings.ANNOTATION_KEYS]
    if bad:
        raise ValueError(f"unknown annotation key(s) {bad}; choose from "
                         f"{sorted(settings.ANNOTATION_KEYS)}")
    return json.dumps(keys, separators=(",", ":"))


def _decode_annotations(raw: str | None) -> list[str]:
    """The stored annotation list, [] when NULL or empty."""
    return json.loads(raw) if raw else []


def set_verdict(*, profile: str, deployment_id: str, file: str, start_s: float,
                scientific_name: str, common_name: str | None,
                confidence: float | None, verdict: str,
                reviewer_id: str | None = None, clip_path: str | None = None,
                remarks: str | None = None,
                clip_mode: str | None = None,
                row_kind: str | None = None,
                draw_params: dict | None = None,
                heard_span: list | tuple | None = None,
                annotations: list | tuple | set | None = None,
                confirmed_from: str | None = None,
                con: sqlite3.Connection | None = None,
                relisten: bool = False) -> None:
    """Record a verdict for (clip, reviewer): upsert the review row + append history.

    Optional fields COALESCE-merge, so None leaves the stored value unchanged;
    `confirmed_from` is written as sent, because it describes this save event.

    `con` (optional) is an open connection from reviews.transaction(), so several
    calls commit or roll back together."""
    if verdict not in VERDICTS:
        raise ValueError(f"invalid verdict {verdict!r}; choose from {VERDICTS}")
    _validate_serving_context(clip_mode, row_kind)
    draw_json = _encode_draw_params(draw_params)
    heard_json = _encode_heard_span(heard_span)
    ann_json = _encode_annotations(annotations)
    reviewer_id = reviewer_id or current_reviewer().reviewer_id
    if confirmed_from is not None and confirmed_from == reviewer_id:
        raise ValueError("a reviewer cannot confirm their own verdict")
    sms = start_ms(start_s)
    now = _now()
    with _write_on(con) as c:
        c.execute(
            """INSERT INTO review (profile, deployment_id, file, start_ms,
                 scientific_name, common_name, confidence, verdict, reviewer_id,
                 remarks, annotations, clip_mode, row_kind,
                 draw_params, heard_span, confirmed_from, updated_at, clip_path)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(profile, deployment_id, file, start_ms, scientific_name,
                 reviewer_id)
               DO UPDATE SET verdict=excluded.verdict,
                 updated_at=excluded.updated_at,
                 confirmed_from=excluded.confirmed_from,
                 common_name=COALESCE(excluded.common_name, review.common_name),
                 confidence=COALESCE(excluded.confidence, review.confidence),
                 remarks=COALESCE(excluded.remarks, review.remarks),
                 annotations=COALESCE(excluded.annotations, review.annotations),
                 clip_mode=COALESCE(excluded.clip_mode, review.clip_mode),
                 row_kind=COALESCE(excluded.row_kind, review.row_kind),
                 draw_params=COALESCE(excluded.draw_params, review.draw_params),
                 heard_span=COALESCE(excluded.heard_span, review.heard_span),
                 clip_path=COALESCE(excluded.clip_path, review.clip_path)""",
            (profile, deployment_id, file, sms, scientific_name, common_name,
             confidence, verdict, reviewer_id, remarks,
             ann_json, clip_mode, row_kind, draw_json, heard_json, confirmed_from,
             now, clip_path))
        # The history row takes remarks and annotations from the stored row after the merge.
        # clip_mode, row_kind, draw_params, heard_span and confirmed_from go in as sent.
        eff = c.execute(
            """SELECT remarks, annotations FROM review WHERE profile=? AND
               deployment_id=? AND file=? AND start_ms=? AND scientific_name=?
               AND reviewer_id=?""",
            (profile, deployment_id, file, sms, scientific_name, reviewer_id)
        ).fetchone()
        c.execute(
            """INSERT INTO review_history (profile, deployment_id, file, start_ms,
                 scientific_name, verdict, reviewer_id, remarks,
                 annotations, clip_mode, row_kind, draw_params, heard_span,
                 confirmed_from, changed_at, relisten)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (profile, deployment_id, file, sms, scientific_name, verdict,
             reviewer_id, eff["remarks"],
             eff["annotations"], clip_mode, row_kind, draw_json, heard_json,
             confirmed_from, now, int(relisten)))


def confirm_verdict(*, profile: str, deployment_id: str, file: str, start_s: float,
                    scientific_name: str, from_reviewer: str,
                    common_name: str | None = None, confidence: float | None = None,
                    reviewer_id: str | None = None,
                    clip_mode: str | None = None, row_kind: str | None = None,
                    draw_params: dict | None = None,
                    heard_span: list | tuple | None = None) -> None:
    """Save *from_reviewer*'s verdict on the clip as the confirming reviewer's own.

    A row from *from_reviewer* that carries only a remark or an annotation raises LookupError.
    The confirming reviewer's stored remarks and annotations stay unchanged."""
    reviewer_id = reviewer_id or current_reviewer().reviewer_id
    if from_reviewer == reviewer_id:
        raise ValueError("a reviewer cannot confirm their own verdict")
    theirs = get_review(profile=profile, deployment_id=deployment_id, file=file,
                        start_s=start_s, scientific_name=scientific_name,
                        reviewer_id=from_reviewer)
    if theirs["verdict"] == "not-reviewed":
        raise LookupError(f"{from_reviewer} has no verdict on this clip to confirm")
    set_verdict(profile=profile, deployment_id=deployment_id, file=file,
                start_s=start_s, scientific_name=scientific_name,
                common_name=common_name, confidence=confidence,
                verdict=theirs["verdict"], reviewer_id=reviewer_id,
                clip_mode=clip_mode, row_kind=row_kind, draw_params=draw_params,
                heard_span=heard_span, confirmed_from=from_reviewer)


def get_review(*, profile: str, deployment_id: str, file: str, start_s: float,
               scientific_name: str, reviewer_id: str | None = None) -> dict:
    """One reviewer's review record for a clip and species."""
    reviewer_id = reviewer_id or current_reviewer().reviewer_id
    with _connect() as con:
        row = con.execute(
            """SELECT verdict, remarks, annotations, confirmed_from, updated_at
               FROM review
               WHERE profile=? AND deployment_id=? AND file=? AND start_ms=?
               AND scientific_name=? AND reviewer_id=?""",
            (profile, deployment_id, file, start_ms(start_s),
             scientific_name, reviewer_id)).fetchone()
    if not row:
        return _not_reviewed()
    return _review_record(row)


def _not_reviewed() -> dict:
    """The record get_review() returns for a clip with no review row."""
    return {"verdict": "not-reviewed", "remarks": None, "annotations": [], "confirmed_from": None,
            "updated_at": None}


def _review_record(row) -> dict:
    """The get_review() record for one `review` row."""
    return {"verdict": row["verdict"], "remarks": row["remarks"],
            "annotations": _decode_annotations(row["annotations"]),
            "confirmed_from": row["confirmed_from"], "updated_at": row["updated_at"]}


def reviews_for_keys(keys, reviewer_id: str | None = None) -> dict[tuple, dict]:
    """Bulk get_review(): the review record for every key given, defaulting a key
    with no row to the same not-reviewed record. Fetched by (deployment_id, file)
    rather than the five-column key, which keeps the IN-list small."""
    reviewer_id = reviewer_id or current_reviewer().reviewer_id
    keys = [tuple(k) for k in keys]
    if not keys:
        return {}
    out = {k: _not_reviewed() for k in keys}
    files = sorted({(k[1], k[2]) for k in keys})
    wanted = set(keys)
    with _connect() as con:
        for i in range(0, len(files), 200):        # 200 files per query
            chunk = files[i:i + 200]
            sql = ("SELECT profile, deployment_id, file, start_ms, scientific_name, "
                   "verdict, remarks, annotations, confirmed_from, "
                   "updated_at FROM review "
                   "WHERE reviewer_id=? AND (deployment_id, file) IN (%s)"
                   % ",".join("(?,?)" for _ in chunk))
            params: list = [reviewer_id]
            for dep, file in chunk:
                params += [dep, file]
            for r in con.execute(sql, params):
                key = (r["profile"], r["deployment_id"], r["file"],
                       r["start_ms"], r["scientific_name"])
                if key in wanted:
                    out[key] = _review_record(r)
    return out


def others_reviews_for_keys(keys, reviewer_id: str | None = None) -> dict[tuple, list]:
    """The other reviewers' review rows for every key given, ordered by display name;
    a key no one else has touched maps to []. A `not-reviewed` row carrying only a
    remark or a flag still comes through. *reviewer_id* is the one excluded."""
    reviewer_id = reviewer_id or current_reviewer().reviewer_id
    keys = [tuple(k) for k in keys]
    out: dict[tuple, list] = {k: [] for k in keys}
    if not keys:
        return out
    files = sorted({(k[1], k[2]) for k in keys})
    with _connect() as con:
        for i in range(0, len(files), 200):
            chunk = files[i:i + 200]
            sql = ("SELECT v.profile, v.deployment_id, v.file, v.start_ms, "
                   "v.scientific_name, v.reviewer_id, "
                   "COALESCE(r.display_name, v.reviewer_id) AS reviewer, "
                   "v.verdict, v.remarks, v.annotations, "
                   "v.confirmed_from, v.updated_at "
                   "FROM review v LEFT JOIN reviewer r ON r.reviewer_id = v.reviewer_id "
                   "WHERE v.reviewer_id != ? AND (v.deployment_id, v.file) IN (%s) "
                   "ORDER BY reviewer, v.reviewer_id"
                   % ",".join("(?,?)" for _ in chunk))
            params: list = [reviewer_id]
            for dep, file in chunk:
                params += [dep, file]
            for r in con.execute(sql, params):
                key = (r["profile"], r["deployment_id"], r["file"],
                       r["start_ms"], r["scientific_name"])
                if key in out:
                    out[key].append({
                        "reviewer_id": r["reviewer_id"], "reviewer": r["reviewer"],
                        **_review_record(r)})
    return out


def get_history(*, profile: str, deployment_id: str, file: str, start_s: float,
                scientific_name: str) -> list[dict]:
    """Full verdict history for one clip (all reviewers), oldest first."""
    with _connect() as con:
        rows = con.execute(
            """SELECT h.verdict,
                      COALESCE(r.display_name, h.reviewer_id) AS reviewer,
                      h.reviewer_id, h.remarks, h.annotations,
                      h.clip_mode, h.row_kind, h.draw_params, h.heard_span,
                      h.confirmed_from,
                      COALESCE(c.display_name, h.confirmed_from) AS confirmed_from_name,
                      h.changed_at, h.relisten
               FROM review_history h
               LEFT JOIN reviewer r ON r.reviewer_id = h.reviewer_id
               LEFT JOIN reviewer c ON c.reviewer_id = h.confirmed_from
               WHERE h.profile=? AND h.deployment_id=? AND h.file=? AND h.start_ms=?
               AND h.scientific_name=? ORDER BY h.id""",
            (profile, deployment_id, file, start_ms(start_s),
             scientific_name)).fetchall()
    out = [dict(r) for r in rows]
    for r in out:      # NULL = the event recorded none, not an empty one
        r["draw_params"] = json.loads(r["draw_params"]) if r["draw_params"] else None
        r["heard_span"] = json.loads(r["heard_span"]) if r["heard_span"] else None
        r["annotations"] = _decode_annotations(r["annotations"])
        r["relisten"] = bool(r["relisten"])
    return out


# --- Human-added detections (the `human` detector) -----------------------------
# Callers canonicalise scientific_name (app.py, via db.canonical_sci) before these
# functions see it.

def add_human_detection(*, deployment_id: str, file: str, start_s: float,
                        end_s: float, scientific_name: str,
                        common_name: str | None = None,
                        site: str | None = None, location: str | None = None,
                        detection_datetime: str | None = None,
                        source_profile: str | None = None,
                        source_scientific_name: str | None = None,
                        reviewer_id: str | None = None,
                        con: sqlite3.Connection | None = None) -> dict:
    """Add a species a reviewer heard in one clip window, or refresh it if they add
    it again; returns the stored row. A re-add never duplicates and never overwrites
    who added it first. `con` (optional) is an open connection from
    reviews.transaction(), so the row and its verdict commit together."""
    if not scientific_name or not scientific_name.strip():
        raise ValueError("scientific_name is required")
    scientific_name = scientific_name.strip()
    reviewer_id = reviewer_id or current_reviewer().reviewer_id
    sms = start_ms(start_s)
    with _write_on(con) as c:
        c.execute(
            """INSERT INTO human_detection (deployment_id, file, start_ms,
                 scientific_name, common_name, start_s, end_s, site, location,
                 detection_datetime, source_profile, source_scientific_name,
                 created_by, created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(deployment_id, file, start_ms, scientific_name)
               DO UPDATE SET
                 common_name=COALESCE(excluded.common_name, human_detection.common_name),
                 end_s=excluded.end_s,
                 site=COALESCE(excluded.site, human_detection.site),
                 location=COALESCE(excluded.location, human_detection.location),
                 detection_datetime=COALESCE(excluded.detection_datetime,
                                             human_detection.detection_datetime),
                 source_profile=COALESCE(excluded.source_profile,
                                         human_detection.source_profile),
                 source_scientific_name=COALESCE(excluded.source_scientific_name,
                                                 human_detection.source_scientific_name)""",
            (deployment_id, file, sms, scientific_name, common_name,
             float(start_s), float(end_s), site, location, detection_datetime,
             source_profile, source_scientific_name, reviewer_id, _now()))
        row = c.execute(
            """SELECT * FROM human_detection WHERE deployment_id=? AND file=?
               AND start_ms=? AND scientific_name=?""",
            (deployment_id, file, sms, scientific_name)).fetchone()
    return dict(row)


# A human detector row is withdrawn when the creating reviewer marks it as "Reject".
# No delete, stays in its own window (greyed) so the reject can be reversed.
def _withdrawn_sql(h: str) -> str:
    return (f"EXISTS (SELECT 1 FROM review w WHERE w.profile='{HUMAN_PROFILE}' "
            f"AND w.deployment_id={h}.deployment_id AND w.file={h}.file "
            f"AND w.start_ms={h}.start_ms AND w.scientific_name={h}.scientific_name "
            f"AND w.reviewer_id={h}.created_by AND w.verdict='reject')")


def human_row_withdrawn(*, deployment_id: str, file: str, start_s: float,
                        scientific_name: str) -> bool:
    """Whether the human row at this key is withdrawn (its creator's current verdict is
    reject). False when there is no row."""
    with _connect() as con:
        row = con.execute(
            f"SELECT {_withdrawn_sql('h')} AS w FROM human_detection h "
            "WHERE h.deployment_id=? AND h.file=? AND h.start_ms=? AND h.scientific_name=?",
            (deployment_id, file, start_ms(start_s), scientific_name)).fetchone()
    return bool(row and row["w"])


def human_rows_for_window(deployment_id: str, file: str, start_s: float) -> list[dict]:
    """Human-added species in one clip window, oldest add first. Withdrawn rows are
    included, flagged `withdrawn` — the window is the one place they still show."""
    with _connect() as con:
        rows = con.execute(
            f"""SELECT h.*, {_withdrawn_sql('h')} AS withdrawn FROM human_detection h
               WHERE h.deployment_id=? AND h.file=? AND h.start_ms=?
               ORDER BY h.created_at, h.scientific_name""",
            (deployment_id, file, start_ms(start_s))).fetchall()
    return [{**dict(r), "withdrawn": bool(r["withdrawn"])} for r in rows]


def human_rows_for_windows(windows) -> dict[tuple, list[dict]]:
    """Bulk human_rows_for_window(): the same rows in the same order for every window
    given, and an empty list for a window with none."""
    windows = [tuple(w) for w in windows]
    if not windows:
        return {}
    out: dict[tuple, list[dict]] = {w: [] for w in windows}
    files = sorted({(w[0], w[1]) for w in windows})
    with _connect() as con:
        for i in range(0, len(files), 200):
            chunk = files[i:i + 200]
            sql = (f"SELECT h.*, {_withdrawn_sql('h')} AS withdrawn FROM human_detection h "
                   "WHERE (h.deployment_id, h.file) IN (%s) "
                   "ORDER BY h.created_at, h.scientific_name"
                   % ",".join("(?,?)" for _ in chunk))
            params: list = []
            for dep, file in chunk:
                params += [dep, file]
            for r in con.execute(sql, params):
                key = (r["deployment_id"], r["file"], r["start_ms"])
                if key in out:
                    out[key].append({**dict(r), "withdrawn": bool(r["withdrawn"])})
    return out


def human_candidates(sci_names: list[str],
                     deployment_ids: list[str] | None = None) -> list[dict]:
    """Human rows for a species (all its synonym names), excluding withdrawn ones,
    optionally scoped to deployments."""
    if not sci_names:
        return []
    sql = ("SELECT * FROM human_detection h WHERE h.scientific_name IN (%s) "
           "AND NOT %s" % (",".join("?" * len(sci_names)), _withdrawn_sql("h")))
    params: list = list(sci_names)
    if deployment_ids is not None:
        if not deployment_ids:
            return []
        sql += " AND h.deployment_id IN (%s)" % ",".join("?" * len(deployment_ids))
        params += deployment_ids
    with _connect() as con:
        rows = con.execute(sql, params).fetchall()
    return [{"deployment_id": r["deployment_id"], "site": r["site"],
             "location": r["location"], "file": r["file"],
             "start_s": r["start_s"], "end_s": r["end_s"],
             "confidence": None, "scientific_name": r["scientific_name"],
             "common_name": r["common_name"],
             "detection_datetime": r["detection_datetime"],
             "lat": "", "lon": "",
             "detector": HUMAN_PROFILE,
             "source_profile": r["source_profile"]} for r in rows]


class HumanSpeciesCount(TypedDict):
    common_name: str | None
    total: int
    last_obs: str | None


def human_species_counts(
        deployment_ids: list[str] | None = None) -> dict[str, HumanSpeciesCount]:
    """Per-species totals across all human rows, optionally scoped to deployments.
    Withdrawn rows are left out."""
    sql = ("SELECT h.scientific_name, MAX(h.common_name) AS common_name, "
           "COUNT(*) AS total, MAX(h.detection_datetime) AS last_obs "
           "FROM human_detection h WHERE NOT " + _withdrawn_sql("h"))
    params: list = []
    if deployment_ids is not None:
        if not deployment_ids:
            return {}
        sql += " AND h.deployment_id IN (%s)" % ",".join("?" * len(deployment_ids))
        params += deployment_ids
    sql += " GROUP BY h.scientific_name"
    with _connect() as con:
        return {r["scientific_name"]: {"common_name": r["common_name"],
                                       "total": r["total"],
                                       "last_obs": r["last_obs"]}
                for r in con.execute(sql, params)}


def _not_on_withdrawn_row(profile: str) -> str:
    """SQL tail for the verdict-count queries over `review`: for the `human` profile,
    drop every verdict sitting on a withdrawn row. Empty for a store profile."""
    if profile != HUMAN_PROFILE:
        return ""
    return (" AND NOT EXISTS (SELECT 1 FROM human_detection h "
            "WHERE h.deployment_id=review.deployment_id AND h.file=review.file "
            "AND h.start_ms=review.start_ms AND h.scientific_name=review.scientific_name "
            "AND " + _withdrawn_sql("h") + ")")


def verdict_counts_by_sci(profile: str,
                          deployment_ids: list[str] | None = None,
                          reviewer_id: str | None = None) -> dict[str, VerdictTally]:
    """Per-species counts of *reviewer_id*'s real verdicts, keyed by scientific name then
    verdict, optionally scoped to deployments."""
    reviewer_id = reviewer_id or current_reviewer().reviewer_id
    sql = ("SELECT scientific_name, verdict, COUNT(*) n FROM review "
           "WHERE profile=? AND reviewer_id=? AND verdict != 'not-reviewed'"
           + _not_on_withdrawn_row(profile))
    params: list = [profile, reviewer_id]
    if deployment_ids is not None:
        sql += " AND deployment_id IN (%s)" % ",".join("?" * len(deployment_ids))
        params += deployment_ids
    sql += " GROUP BY scientific_name, verdict"
    out: dict[str, VerdictTally] = {}
    with _connect() as con:
        for r in con.execute(sql, params):
            out.setdefault(r["scientific_name"], {})[r["verdict"]] = r["n"]
    return out


def reviewed_verdicts(*, scientific_name: str, profiles: list[str],
                      deployment_ids: list[str] | None = None,
                      reviewer_id: str | None = None,
                      include_unreviewed: bool = False) -> dict[ReviewKey, dict]:
    """The review record of each of the species' clips *reviewer_id* has reviewed,
    optionally scoped to deployments. Real verdicts only, unless `include_unreviewed`
    adds the not-reviewed rows that carry a remark or an annotation."""
    reviewer_id = reviewer_id or current_reviewer().reviewer_id
    if not profiles:
        return {}
    sql = ("SELECT profile, deployment_id, file, start_ms, verdict, remarks, "
           "annotations FROM review "
           "WHERE scientific_name=? AND reviewer_id=? "
           "AND profile IN (%s)" % ",".join("?" * len(profiles)))
    params: list = [scientific_name, reviewer_id, *profiles]
    if not include_unreviewed:
        sql += " AND verdict != 'not-reviewed'"
    if deployment_ids is not None:
        if not deployment_ids:
            return {}
        sql += " AND deployment_id IN (%s)" % ",".join("?" * len(deployment_ids))
        params += deployment_ids
    with _connect() as con:
        return {(r["profile"], r["deployment_id"], r["file"], r["start_ms"]):
                {"verdict": r["verdict"], "remarks": r["remarks"],
                 "annotations": _decode_annotations(r["annotations"])}
                for r in con.execute(sql, params)}


def relisten_kind(row_kind: str | None) -> str:
    """The re-listen draw a first verdict belongs to, from its row_kind."""
    return "row" if row_kind in ("cospecies", "crossgrid") else "own"


def record_relisten(*, profile: str, deployment_id: str, file: str, start_s: float,
                    scientific_name: str, verdict: str,
                    reviewer_id: str | None = None,
                    common_name: str | None = None, confidence: float | None = None,
                    remarks: str | None = None,
                    annotations: list | tuple | set | None = None,
                    clip_mode: str | None = None, row_kind: str | None = None,
                    draw_params: dict | None = None,
                    heard_span: list | tuple | None = None) -> dict:
    """Save a blind re-listen as the reviewer's verdict and compare it with the stored one.
    The save clears a stored confirmed_from: a blind verdict is the reviewer's own."""
    if verdict not in VERDICTS or verdict == "not-reviewed":
        raise ValueError(f"a re-listen needs a verdict, got {verdict!r}")
    reviewer_id = reviewer_id or current_reviewer().reviewer_id
    current = get_review(profile=profile, deployment_id=deployment_id, file=file,
                         start_s=start_s, scientific_name=scientific_name,
                         reviewer_id=reviewer_id)
    if current["verdict"] == "not-reviewed":
        raise LookupError("a re-listen needs a stored verdict to compare with")
    events = verdict_event_summary(scientific_name=scientific_name, profiles=[profile],
                                   reviewer_id=reviewer_id)
    first = events.get((profile, deployment_id, file, start_ms(start_s)), {})
    kind = relisten_kind(first.get("first_row_kind"))
    params = dict(draw_params or {})
    params["relisten"] = {"previous": current["verdict"], "kind": kind}
    set_verdict(profile=profile, deployment_id=deployment_id, file=file, start_s=start_s,
                scientific_name=scientific_name, common_name=common_name,
                confidence=confidence, verdict=verdict, reviewer_id=reviewer_id,
                remarks=remarks or None, annotations=annotations or None,
                clip_mode=clip_mode, row_kind=row_kind, draw_params=params,
                heard_span=heard_span, relisten=True)
    return {"previous": current["verdict"], "blind": verdict, "kind": kind,
            "agree": current["verdict"] == verdict}


def relisten_events(profiles: list[str], scientific_name: str | None = None,
                    reviewer_id: str | None = None, *,
                    every_reviewer: bool = False) -> list[dict]:
    """The re-listen events on *profiles*, each with the verdict it replaced."""
    reviewer_id = reviewer_id or current_reviewer().reviewer_id
    if not profiles:
        return []
    sql = ("SELECT profile, scientific_name, verdict, draw_params, reviewer_id, changed_at "
           "FROM review_history WHERE relisten=1 AND profile IN (%s)"
           % ",".join("?" * len(profiles)))
    params: list = [*profiles]
    if not every_reviewer:
        sql += " AND reviewer_id=?"
        params.append(reviewer_id)
    if scientific_name is not None:
        sql += " AND scientific_name=?"
        params.append(scientific_name)
    out = []
    with _connect() as con:
        for r in con.execute(sql, params):
            dp = json.loads(r["draw_params"]) if r["draw_params"] else {}
            rl = dp.get("relisten") or {}
            out.append({"profile": r["profile"], "scientific_name": r["scientific_name"],
                        "reviewer_id": r["reviewer_id"], "changed_at": r["changed_at"],
                        "blind": r["verdict"], "previous": rl.get("previous"),
                        "kind": rl.get("kind"), "agree": rl.get("previous") == r["verdict"]})
    return out


def verdict_event_summary(*, scientific_name: str, profiles: list[str],
                          reviewer_id: str | None = None) -> dict[ReviewKey, dict]:
    """Per clip of the species: the row kind of its first real verdict and the history id
    of its latest event of any kind, re-listens included."""
    reviewer_id = reviewer_id or current_reviewer().reviewer_id
    if not profiles:
        return {}
    sql = ("SELECT id, profile, deployment_id, file, start_ms, verdict, row_kind "
           "FROM review_history WHERE scientific_name=? AND reviewer_id=? "
           "AND profile IN (%s) ORDER BY id" % ",".join("?" * len(profiles)))
    out: dict[ReviewKey, dict] = {}
    with _connect() as con:
        for r in con.execute(sql, [scientific_name, reviewer_id, *profiles]):
            key = (r["profile"], r["deployment_id"], r["file"], r["start_ms"])
            ev = out.setdefault(key, {"first_row_kind": None, "last_id": 0, "_first": False})
            if r["verdict"] != "not-reviewed" and not ev["_first"]:
                ev["first_row_kind"] = r["row_kind"]
                ev["_first"] = True
            ev["last_id"] = r["id"]
    for ev in out.values():
        del ev["_first"]
    return out


def history_ids(reviewer_id: str | None = None) -> list[int]:
    """The ids of every history event of the reviewer, ascending. Ids are assigned in save
    order, so the events after a given id are the saves made since it."""
    reviewer_id = reviewer_id or current_reviewer().reviewer_id
    with _connect() as con:
        return [r[0] for r in con.execute(
            "SELECT id FROM review_history WHERE reviewer_id=? ORDER BY id", (reviewer_id,))]


def verdicts_for_profiles(profiles: list[str],
                          reviewer_id: str | None = None) -> list[dict]:
    """Every real verdict of *reviewer_id* on the profiles' clips."""
    reviewer_id = reviewer_id or current_reviewer().reviewer_id
    if not profiles:
        return []
    sql = ("SELECT profile, deployment_id, file, start_ms, scientific_name, verdict "
           "FROM review WHERE reviewer_id=? AND verdict != 'not-reviewed' "
           "AND profile IN (%s)" % ",".join("?" * len(profiles)))
    with _connect() as con:
        return [dict(r) for r in con.execute(sql, [reviewer_id, *profiles])]


def reviewed_count_by_deployment(profile: str) -> dict[str, int]:
    """Real verdicts per deployment for the profile, across all reviewers."""
    with _connect() as con:
        rows = con.execute(
            """SELECT deployment_id, COUNT(*) n FROM review
               WHERE profile=? AND verdict != 'not-reviewed'
               GROUP BY deployment_id""", (profile,)).fetchall()
    return {r["deployment_id"]: r["n"] for r in rows}


def set_signoff(deployment_id: str, signed_off: bool,
                reviewer: str | None = None) -> None:
    """Record or clear a deployment's sign-off that its local audio is safe to remove
    from disk, with the reviewer's display name."""
    reviewer = reviewer or current_reviewer().display_name
    with _connect() as con:
        con.execute(
            """INSERT INTO deployment_signoff (deployment_id, signed_off, reviewer,
                 updated_at) VALUES (?,?,?,?)
               ON CONFLICT(deployment_id) DO UPDATE SET
                 signed_off=excluded.signed_off, reviewer=excluded.reviewer,
                 updated_at=excluded.updated_at""",
            (deployment_id, 1 if signed_off else 0, reviewer, _now()))


# --- Reference-clip reports ----------------------------------------------------

def _report_record(row) -> dict:
    d = dict(row)
    d["reasons"] = json.loads(d["reasons"] or "[]")
    return d


def add_reference_report(*, scientific_name: str, asset_profile: str, clip_file: str,
                         clip_index: int | None, reasons: list[str],
                         comment: str | None, reporter_id: str | None = None) -> dict:
    """Append a reviewer's report about a reference clip and return the stored row."""
    bad = [r for r in reasons if r not in settings.REFERENCE_REPORT_REASONS]
    if bad:
        raise ValueError(f"unknown reason(s) {bad!r}; choose from "
                         f"{tuple(settings.REFERENCE_REPORT_REASONS)}")
    comment = (comment or "").strip() or None
    if not reasons and not comment:
        raise ValueError("a report needs at least one reason or a comment")
    reporter_id = reporter_id or current_reviewer().reviewer_id
    with _connect() as con:
        cur = con.execute(
            """INSERT INTO reference_report (scientific_name, asset_profile, clip_file,
                 clip_index, reasons, comment, reporter_id, created_at)
               VALUES (?,?,?,?,?,?,?,?)""",
            (scientific_name, asset_profile, clip_file, clip_index,
             json.dumps(list(dict.fromkeys(reasons))), comment, reporter_id, _now()))
        row = con.execute("SELECT * FROM reference_report WHERE id=?",
                          (cur.lastrowid,)).fetchone()
    return _report_record(row)


def reference_reports(open_only: bool = True) -> list[dict]:
    """Reference-clip reports, newest first. `open_only` leaves out the handled ones."""
    where = "WHERE handled_at IS NULL" if open_only else ""
    with _connect() as con:
        rows = con.execute(f"SELECT * FROM reference_report {where} "
                           "ORDER BY id DESC").fetchall()
    return [_report_record(r) for r in rows]


def handle_reference_report(report_id: int, handled_by: str | None = None) -> dict | None:
    """Mark a reference-clip report handled, or None when there is no such report. A
    second call keeps the first handled_at and handled_by."""
    handled_by = handled_by or current_reviewer().reviewer_id
    with _connect() as con:
        con.execute("""UPDATE reference_report SET handled_at=COALESCE(handled_at, ?),
                         handled_by=COALESCE(handled_by, ?) WHERE id=?""",
                    (_now(), handled_by, report_id))
        row = con.execute("SELECT * FROM reference_report WHERE id=?",
                          (report_id,)).fetchone()
    return _report_record(row) if row else None


class Signoff(TypedDict):
    signed_off: bool
    reviewer: str
    updated_at: str


def get_signoffs() -> dict[str, Signoff]:
    """Every sign-off, keyed by deployment_id."""
    with _connect() as con:
        rows = con.execute(
            "SELECT deployment_id, signed_off, reviewer, updated_at "
            "FROM deployment_signoff").fetchall()
    return {r["deployment_id"]: {"signed_off": bool(r["signed_off"]),
                                 "reviewer": r["reviewer"],
                                 "updated_at": r["updated_at"]} for r in rows}


# --- The reviewer lookup table ---------------------------------------------------

def ensure_reviewer(reviewer_id: str, display_name: str | None = None, *,
                    email: str | None = None, inat_username: str | None = None) -> None:
    """Upsert one `reviewer` row. A blank or None field leaves the stored value
    unchanged."""
    with _connect() as con:
        con.execute(
            """INSERT INTO reviewer (reviewer_id, name, display_name, email, inat_username)
               VALUES (?,?,?,?,?)
               ON CONFLICT(reviewer_id) DO UPDATE SET
                 name=COALESCE(NULLIF(excluded.name, ''), reviewer.name),
                 display_name=COALESCE(NULLIF(excluded.display_name, ''),
                                       reviewer.display_name),
                 email=COALESCE(NULLIF(excluded.email, ''), reviewer.email),
                 inat_username=COALESCE(NULLIF(excluded.inat_username, ''),
                                        reviewer.inat_username)""",
            (reviewer_id, display_name or reviewer_id, display_name or reviewer_id,
             (email or "").lower() or None, inat_username or None))


def ensure_configured_reviewers() -> None:
    """Upsert the `reviewer` rows for this deployment's reviewer (settings.REVIEWER_ID) and
    the extra settings.REVIEWERS."""
    ensure_reviewer(settings.REVIEWER_ID, settings.REVIEWER,
                    email=settings.REVIEWER_EMAIL)
    for rid, display, email in settings.REVIEWERS:
        ensure_reviewer(rid, display, email=email)


def reviewer_by_email(email: str) -> dict | None:
    """The `reviewer` row with this email, matched case-insensitively, or None."""
    with _connect() as con:
        row = con.execute(
            "SELECT reviewer_id, display_name FROM reviewer WHERE lower(email)=lower(?)",
            (email,)).fetchone()
    return dict(row) if row else None


def reviewer_ids_with_verdicts() -> set[str]:
    """Every reviewer_id with a row in review or review_history."""
    with _connect() as con:
        rows = con.execute("SELECT DISTINCT reviewer_id FROM review UNION "
                           "SELECT DISTINCT reviewer_id FROM review_history").fetchall()
    return {r[0] for r in rows}


class ReviewerName(TypedDict):
    reviewer_id: str
    display_name: str


def reviewers_with_verdicts() -> list[ReviewerName]:
    """Every reviewer with a row in `review`, ordered by display name. The id stands in
    for a reviewer the `reviewer` table lacks."""
    with _connect() as con:
        rows = con.execute(
            """SELECT ids.reviewer_id,
                      COALESCE(r.display_name, ids.reviewer_id) AS display_name
               FROM (SELECT DISTINCT reviewer_id FROM review) ids
               LEFT JOIN reviewer r ON r.reviewer_id = ids.reviewer_id
               ORDER BY display_name, ids.reviewer_id""").fetchall()
    return [{"reviewer_id": r["reviewer_id"], "display_name": r["display_name"]}
            for r in rows]


def backup(dest: Path) -> Path:
    """A consistent copy of the live store at *dest*, by VACUUM INTO, which refuses an
    existing *dest*."""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with _connect() as con:
        con.execute("VACUUM INTO ?", (str(dest),))
    return dest
