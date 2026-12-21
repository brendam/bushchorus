"""Tests for reviews.py, the verdict store in reviews.sqlite."""
from __future__ import annotations

import functools

import pytest

from webapp import reviews, settings
from webapp.tests._helpers import LOC_1, LOC_2, ClipKey, ClipWindow, WindowKey, verdict_of

CLIP = ClipKey(profile="birds", deployment_id=LOC_1,
               file="20240912_030750.WAV", start_s=39.0,
               scientific_name="Acanthiza reguloides")


@pytest.fixture
def db(review_dir):
    reviews.init_db()
    return review_dir


def _at(start_s: float) -> ClipKey:
    """CLIP at another start_s."""
    return ClipKey(**{**CLIP, "start_s": start_s})


def _save_clip():
    """set_verdict with CLIP and a placeholder common_name and confidence bound."""
    return functools.partial(reviews.set_verdict, **CLIP,
                             common_name="x", confidence=0.5)


def test_start_ms_rounds_to_milliseconds():
    assert reviews.start_ms(39.0) == 39000
    assert reviews.start_ms(42.001) == 42001
    assert reviews.start_ms(0.0014) == 1
    assert reviews.start_ms(0.0016) == 2


def test_missing_row_is_not_reviewed(db):
    assert verdict_of(**CLIP) == "not-reviewed"


def test_set_then_get_verdict(db):
    reviews.set_verdict(**CLIP, common_name="Buff-rumped Thornbill",
                        confidence=0.63, verdict="accept")
    assert verdict_of(**CLIP) == "accept"


def test_change_of_mind_updates_row_and_appends_history(db):
    for v in ("accept", "reject", "uncertain"):
        reviews.set_verdict(**CLIP, common_name="Buff-rumped Thornbill",
                            confidence=0.63, verdict=v)
    # the review row holds the last verdict
    assert verdict_of(**CLIP) == "uncertain"
    # the history keeps every save in order
    hist = reviews.get_history(**CLIP)
    assert [h["verdict"] for h in hist] == ["accept", "reject", "uncertain"]
    assert all(h["reviewer"] == settings.REVIEWER for h in hist)  # the reviewer's display name
    assert all(h["changed_at"] for h in hist)


def test_invalid_verdict_rejected(db):
    with pytest.raises(ValueError):
        reviews.set_verdict(**CLIP, common_name="x", confidence=0.5,
                            verdict="maybe")


def test_clip_key_is_stable_across_float_noise(db):
    """A start_s within half a millisecond maps to the same start_ms row."""
    reviews.set_verdict(**_at(39.0), common_name="x",
                        confidence=0.5, verdict="accept")
    reviews.set_verdict(**_at(39.0004), common_name="x",
                        confidence=0.5, verdict="reject")
    assert verdict_of(**_at(39.0)) == "reject"


def test_verdict_counts_by_sci_scoped(db):
    reviews.set_verdict(**CLIP, common_name="Buff-rumped Thornbill",
                        confidence=0.63, verdict="accept")
    reviews.set_verdict(profile="birds", deployment_id=LOC_2,
                        file="x.WAV", start_s=1.0,
                        scientific_name="Acanthiza reguloides",
                        common_name="Buff-rumped Thornbill", confidence=0.7,
                        verdict="reject")
    # with no deployment list, every deployment of the profile counts
    counts = reviews.verdict_counts_by_sci("birds")
    assert counts["Acanthiza reguloides"] == {"accept": 1, "reject": 1}
    # a deployment list limits the counts to those deployments
    scoped = reviews.verdict_counts_by_sci("birds", [LOC_1])
    assert scoped["Acanthiza reguloides"] == {"accept": 1}


def test_not_reviewed_excluded_from_counts(db):
    reviews.set_verdict(**CLIP, common_name="x", confidence=0.5,
                        verdict="not-reviewed")
    assert reviews.verdict_counts_by_sci("birds") == {}


def test_schema_version_stamped(db):
    import sqlite3
    con = sqlite3.connect(db / "reviews.sqlite")
    assert con.execute("PRAGMA user_version").fetchone()[0] == reviews.SCHEMA_VERSION
    con.close()


def test_signoff_set_get_and_toggle(db):
    assert reviews.get_signoffs() == {}
    reviews.set_signoff(LOC_1, True)
    rec = reviews.get_signoffs()[LOC_1]
    assert rec["signed_off"] is True and rec["reviewer"] == settings.REVIEWER and rec["updated_at"]
    # signing off with False updates the same row
    reviews.set_signoff(LOC_1, False)
    assert reviews.get_signoffs()[LOC_1]["signed_off"] is False
    assert len(reviews.get_signoffs()) == 1


def test_reviewed_count_by_deployment(db):
    reviews.set_verdict(**CLIP, common_name="Buff-rumped Thornbill",
                        confidence=0.63, verdict="accept")
    reviews.set_verdict(profile="birds", deployment_id=LOC_2,
                        file="x.WAV", start_s=1.0,
                        scientific_name="Acanthiza reguloides",
                        common_name="Buff-rumped Thornbill", confidence=0.7,
                        verdict="reject")
    assert reviews.reviewed_count_by_deployment("birds") == {
        LOC_1: 1, LOC_2: 1}


def test_reviewed_count_excludes_not_reviewed(db):
    reviews.set_verdict(**CLIP, common_name="x", confidence=0.5,
                        verdict="not-reviewed")
    assert reviews.reviewed_count_by_deployment("birds") == {}


def test_fresh_db_lands_at_current_version_with_all_tables(review_dir):
    import sqlite3
    reviews.init_db()
    con = sqlite3.connect(review_dir / "reviews.sqlite")
    assert con.execute("PRAGMA user_version").fetchone()[0] == reviews.SCHEMA_VERSION
    tables = {r[0] for r in con.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    con.close()
    assert {"review", "review_history", "deployment_signoff"} <= tables


def test_migration_runner_upgrades_existing_db_and_preserves_data(review_dir, monkeypatch):
    import sqlite3
    reviews.init_db()
    reviews.set_verdict(**CLIP, common_name="Buff-rumped Thornbill",
                        confidence=0.63, verdict="accept")
    base = reviews.SCHEMA_VERSION

    # a patched-in next version whose migration adds one column
    monkeypatch.setattr(reviews, "SCHEMA_VERSION", base + 1)
    monkeypatch.setattr(reviews, "_MIGRATIONS", {
        base + 1: lambda con: con.execute("ALTER TABLE review ADD COLUMN notes TEXT")})
    reviews.init_db()

    con = sqlite3.connect(review_dir / "reviews.sqlite")
    assert con.execute("PRAGMA user_version").fetchone()[0] == base + 1
    cols = {r[1] for r in con.execute("PRAGMA table_info(review)")}
    n = con.execute("SELECT COUNT(*) FROM review WHERE verdict='accept'").fetchone()[0]
    con.close()
    assert "notes" in cols
    assert n == 1


def test_migration_snapshots_the_db_before_touching_it(review_dir, monkeypatch):
    import sqlite3
    reviews.init_db()
    reviews.set_verdict(**CLIP, common_name="x", confidence=0.5, verdict="accept")
    base = reviews.SCHEMA_VERSION
    monkeypatch.setattr(reviews, "SCHEMA_VERSION", base + 1)
    monkeypatch.setattr(reviews, "_MIGRATIONS", {
        base + 1: lambda con: con.execute("ALTER TABLE review ADD COLUMN notes TEXT")})
    reviews.init_db()

    snaps = list(review_dir.glob(f"reviews-premigrate-v{base}-*.sqlite"))
    assert len(snaps) == 1
    snap = snaps[0]
    con = sqlite3.connect(snap)
    cols = {r[1] for r in con.execute("PRAGMA table_info(review)")}
    n = con.execute("SELECT COUNT(*) FROM review").fetchone()[0]
    con.close()
    assert "notes" not in cols and n == 1


def test_unregistered_migration_refuses_rather_than_skips(review_dir, monkeypatch):
    reviews.init_db()
    base = reviews.SCHEMA_VERSION
    monkeypatch.setattr(reviews, "SCHEMA_VERSION", base + 1)
    monkeypatch.setattr(reviews, "_MIGRATIONS", {})
    with pytest.raises(RuntimeError, match="no migration registered"):
        reviews.init_db()


def test_db_newer_than_code_is_refused(review_dir, monkeypatch):
    import sqlite3
    reviews.init_db()
    con = sqlite3.connect(review_dir / "reviews.sqlite")
    con.execute(f"PRAGMA user_version = {reviews.SCHEMA_VERSION + 5}")
    con.commit()
    con.close()
    with pytest.raises(RuntimeError, match="Refusing to run against a newer DB"):
        reviews.init_db()


def _half_applied(con):
    """A migration that raises after its first ALTER."""
    con.execute("ALTER TABLE review ADD COLUMN notes TEXT")
    raise RuntimeError("boom between two ALTERs")


def test_a_migration_that_crashes_midway_leaves_no_trace_and_the_retry_succeeds(
        review_dir, monkeypatch):
    """The ALTER before the raise rolls back with the migration's transaction."""
    import sqlite3
    reviews.init_db()
    reviews.set_verdict(**CLIP, common_name="x", confidence=0.5, verdict="accept")
    base = reviews.SCHEMA_VERSION
    monkeypatch.setattr(reviews, "SCHEMA_VERSION", base + 1)
    monkeypatch.setattr(reviews, "_MIGRATIONS", {base + 1: _half_applied})
    with pytest.raises(RuntimeError, match="boom"):
        reviews.init_db()

    con = sqlite3.connect(review_dir / "reviews.sqlite")
    cols = {r[1] for r in con.execute("PRAGMA table_info(review)")}
    v = con.execute("PRAGMA user_version").fetchone()[0]
    con.close()
    assert "notes" not in cols, "the half-applied ALTER was not rolled back"
    assert v == base

    # retry with a migration that completes
    monkeypatch.setattr(reviews, "_MIGRATIONS", {
        base + 1: lambda con: con.execute("ALTER TABLE review ADD COLUMN notes TEXT")})
    reviews.init_db()
    con = sqlite3.connect(review_dir / "reviews.sqlite")
    cols = {r[1] for r in con.execute("PRAGMA table_info(review)")}
    v = con.execute("PRAGMA user_version").fetchone()[0]
    n = con.execute("SELECT COUNT(*) FROM review WHERE verdict='accept'").fetchone()[0]
    con.close()
    assert "notes" in cols and v == base + 1 and n == 1


def test_a_retried_migration_can_snapshot_again(review_dir, monkeypatch):
    reviews.init_db()
    base = reviews.SCHEMA_VERSION
    monkeypatch.setattr(reviews, "SCHEMA_VERSION", base + 1)
    monkeypatch.setattr(reviews, "_MIGRATIONS", {base + 1: _half_applied})
    with pytest.raises(RuntimeError, match="boom"):
        reviews.init_db()
    assert len(list(review_dir.glob(f"reviews-premigrate-v{base}-*.sqlite"))) == 1

    monkeypatch.setattr(reviews, "_MIGRATIONS", {
        base + 1: lambda con: con.execute("ALTER TABLE review ADD COLUMN notes TEXT")})
    reviews.init_db()
    assert len(list(review_dir.glob(f"reviews-premigrate-v{base}-*.sqlite"))) == 2


# --- Verdict vocabulary, reviewers and corrections ----------------------------

def test_each_verdict_is_accepted_and_an_unknown_word_refused(db):
    for v in ("accept", "likely", "uncertain", "reject", "not-reviewed"):
        reviews.set_verdict(**CLIP, common_name="x", confidence=0.5, verdict=v)
        assert verdict_of(**CLIP) == v
    with pytest.raises(ValueError):
        reviews.set_verdict(**CLIP, common_name="x", confidence=0.5, verdict="maybe")


def test_reviewer_table_seeded_and_history_shows_display_name(db):
    import sqlite3
    reviews.set_verdict(**CLIP, common_name="x", confidence=0.5, verdict="likely")
    con = sqlite3.connect(db / "reviews.sqlite")
    row = con.execute("SELECT display_name FROM reviewer WHERE reviewer_id=?",
                      (settings.REVIEWER_ID,)).fetchone()
    rid = con.execute("SELECT reviewer_id FROM review").fetchone()[0]
    con.close()
    assert row == (settings.REVIEWER,)
    assert rid == settings.REVIEWER_ID
    assert reviews.get_history(**CLIP)[0]["reviewer"] == settings.REVIEWER


def test_reviewer_id_is_part_of_the_key(db):
    reviews.set_verdict(**CLIP, common_name="x", confidence=0.5, verdict="accept")
    reviews.set_verdict(**CLIP, common_name="x", confidence=0.5, verdict="reject",
                        reviewer_id="alice")
    assert verdict_of(**CLIP) == "accept"  # no reviewer_id reads the default reviewer
    assert verdict_of(**CLIP, reviewer_id="alice") == "reject"


def test_set_and_get_remarks(db):
    reviews.set_verdict(**CLIP, common_name="x", confidence=0.5, verdict="reject",
                        remarks="loud, near road")
    rev = reviews.get_review(**CLIP)
    h = reviews.get_history(**CLIP)[-1]
    assert rev == {"verdict": "reject", "remarks": "loud, near road", "annotations": [],
                   "confirmed_from": None, "updated_at": h["changed_at"]}
    assert h["remarks"] == "loud, near road"


def test_remarks_unchanged_when_none_cleared_when_empty(db):
    reviews.set_verdict(**CLIP, common_name="x", confidence=0.5, verdict="reject",
                        remarks="whistle")
    reviews.set_verdict(**CLIP, common_name="x", confidence=0.5, verdict="uncertain")
    assert reviews.get_review(**CLIP)["remarks"] == "whistle"
    reviews.set_verdict(**CLIP, common_name="x", confidence=0.5, verdict="uncertain",
                        remarks="")
    assert reviews.get_review(**CLIP)["remarks"] == ""


def test_get_review_defaults_when_no_row(db):
    assert reviews.get_review(**CLIP) == {
        "verdict": "not-reviewed", "remarks": None,
        "annotations": [], "confirmed_from": None, "updated_at": None}


def test_a_fresh_store_draws_an_order_salt_and_keeps_it(review_dir):
    reviews.init_db()
    salt = reviews.order_salt()
    assert len(salt) == 16 and int(salt, 16) >= 0
    reviews.init_db()                      # a second start keeps the salt
    assert reviews.order_salt() == salt


def test_two_stores_draw_different_salts(review_dir, tmp_path, monkeypatch):
    reviews.init_db()
    first = reviews.order_salt()
    other = tmp_path / "other"
    monkeypatch.setattr(settings, "REVIEW_DIR", other)
    monkeypatch.setattr(settings, "REVIEWS_DB", other / "reviews.sqlite")
    monkeypatch.setattr(settings, "CLIP_CACHE_DIR", other / "clip-cache")
    reviews.init_db()
    assert reviews.order_salt() != first


# --- transaction(): several writes commit or roll back as one ------------------

def test_transaction_commits_every_write(db):
    with reviews.transaction() as con:
        reviews.set_verdict(**CLIP, common_name="Buff-rumped Thornbill",
                            confidence=0.63, verdict="accept", con=con)
        reviews.set_verdict(profile="frogs", deployment_id=CLIP["deployment_id"],
                            file=CLIP["file"], start_s=CLIP["start_s"],
                            scientific_name="Crinia signifera", common_name=None,
                            confidence=None, verdict="likely", con=con)
    assert verdict_of(**CLIP) == "accept"
    assert verdict_of(
        profile="frogs", deployment_id=CLIP["deployment_id"], file=CLIP["file"],
        start_s=CLIP["start_s"], scientific_name="Crinia signifera") == "likely"


def test_transaction_rolls_back_an_earlier_write_when_a_later_one_raises(db):
    """The failed save rolls back the earlier accept and its history row."""
    with pytest.raises(ValueError):
        with reviews.transaction() as con:
            reviews.set_verdict(**CLIP, common_name="Buff-rumped Thornbill",
                                confidence=0.63, verdict="accept", con=con)
            reviews.set_verdict(**CLIP, common_name=None, confidence=None,
                                verdict="accept",
                                annotations=["not-a-real-annotation"], con=con)
    assert verdict_of(**CLIP) == "not-reviewed"
    assert reviews.get_history(**CLIP) == []


def test_transaction_rolls_back_a_human_row_too(db):
    with pytest.raises(ValueError):
        with reviews.transaction() as con:
            reviews.add_human_detection(
                deployment_id=CLIP["deployment_id"], file=CLIP["file"],
                start_s=CLIP["start_s"], end_s=42.0,
                scientific_name="Vulpes vulpes", con=con)
            reviews.set_verdict(
                profile=reviews.HUMAN_PROFILE,
                deployment_id=CLIP["deployment_id"], file=CLIP["file"],
                start_s=CLIP["start_s"], scientific_name="Vulpes vulpes",
                common_name=None, confidence=None, verdict="likely",
                heard_span=[9.0, 1.0], con=con)  # lo >= hi raises ValueError
    assert reviews.human_rows_for_window(
        CLIP["deployment_id"], CLIP["file"], CLIP["start_s"]) == []


def test_backup_writes_a_consistent_copy(db, tmp_path):
    """backup() writes a queryable copy with the live rows, creating the destination's
    directory."""
    reviews.set_verdict(**CLIP, common_name="Buff-rumped Thornbill",
                        confidence=0.63, verdict="accept")
    dest = tmp_path / "backups" / "reviews-backup.sqlite"
    out = reviews.backup(dest)
    assert out == dest and out.exists()
    import sqlite3
    con = sqlite3.connect(out)
    n = con.execute("SELECT COUNT(*) FROM review WHERE verdict='accept'").fetchone()[0]
    con.close()
    assert n == 1


def test_reviewed_verdicts_maps_key_to_verdict_remarks_and_annotations(db):
    reviews.set_verdict(**CLIP, common_name="Buff-rumped Thornbill", confidence=0.6,
                        verdict="reject", annotations=["chainsaw"],
                        remarks="firewood?")
    m = reviews.reviewed_verdicts(scientific_name="Acanthiza reguloides",
                                  profiles=["birds"], deployment_ids=None)
    key = ("birds", LOC_1, CLIP["file"], reviews.start_ms(39.0))
    assert m[key] == {"verdict": "reject", "remarks": "firewood?",
                      "annotations": ["chainsaw"]}


def test_reviewed_verdicts_excludes_not_reviewed_and_other_profiles(db):
    reviews.set_verdict(**CLIP, common_name="x", confidence=0.5, verdict="not-reviewed")
    assert reviews.reviewed_verdicts(
        scientific_name="Acanthiza reguloides", profiles=["birds"]) == {}
    # a reviewed birds row is excluded from a frogs query
    reviews.set_verdict(**CLIP, common_name="x", confidence=0.5, verdict="accept")
    assert reviews.reviewed_verdicts(
        scientific_name="Acanthiza reguloides", profiles=["frogs"]) == {}
    assert reviews.reviewed_verdicts(
        scientific_name="Acanthiza reguloides", profiles=["birds"])


# --- Save provenance: clip_mode, row_kind, draw_params -------------------------
# Each verdict records the page context it was saved under. A save without it
# records NULL in the history row.

def _raw(review_dir):
    import sqlite3
    return sqlite3.connect(review_dir / "reviews.sqlite")


def test_set_verdict_records_clip_mode_and_row_kind(db):
    reviews.set_verdict(**CLIP, common_name="Buff-rumped Thornbill", confidence=0.63,
                        verdict="accept", clip_mode="random:birds", row_kind="primary")
    con = _raw(db)
    assert con.execute("SELECT clip_mode, row_kind FROM review").fetchone() == \
        ("random:birds", "primary")
    assert con.execute("SELECT clip_mode, row_kind FROM review_history").fetchone() == \
        ("random:birds", "primary")
    con.close()
    h = reviews.get_history(**CLIP)[-1]
    assert h["clip_mode"] == "random:birds" and h["row_kind"] == "primary"


def test_unknown_context_stays_null_and_never_wipes(db):
    """A save without clip_mode or row_kind keeps the stored values and records None in
    history."""
    save = _save_clip()
    save(verdict="accept")
    con = _raw(db)
    assert con.execute("SELECT clip_mode, row_kind FROM review").fetchone() == (None, None)
    con.close()
    save(verdict="accept", clip_mode="random", row_kind="primary")
    save(verdict="reject")
    con = _raw(db)
    assert con.execute("SELECT clip_mode, row_kind FROM review").fetchone() == \
        ("random", "primary")
    con.close()
    assert [h["clip_mode"] for h in reviews.get_history(**CLIP)] == \
        [None, "random", None]


def test_known_context_overwrites_previous(db):
    save = _save_clip()
    save(verdict="accept", clip_mode="random", row_kind="primary")
    save(verdict="accept", clip_mode="all", row_kind="cospecies")
    con = _raw(db)
    assert con.execute("SELECT clip_mode, row_kind FROM review").fetchone() == \
        ("all", "cospecies")
    con.close()


def test_invalid_serving_context_rejected(db):
    with pytest.raises(ValueError):
        reviews.set_verdict(**CLIP, common_name="x", confidence=0.5, verdict="accept",
                            clip_mode="sideways")
    with pytest.raises(ValueError):
        reviews.set_verdict(**CLIP, common_name="x", confidence=0.5, verdict="accept",
                            row_kind="banana")
    assert verdict_of(**CLIP) == "not-reviewed"


def test_set_verdict_records_draw_params(db):
    """draw_params is stored as JSON on the review and history rows and read back as a dict."""
    import json
    reviews.set_verdict(**CLIP, common_name="Buff-rumped Thornbill", confidence=0.63,
                        verdict="accept", clip_mode="random", row_kind="primary",
                        draw_params={"scope": "all", "scope_ids": None,
                                     "status": "not-reviewed", "q": "", "n": 10,
                                     "seed": 0, "pool_n": 123})
    con = _raw(db)
    raw = con.execute("SELECT draw_params FROM review").fetchone()[0]
    hraw = con.execute("SELECT draw_params FROM review_history").fetchone()[0]
    # the column holds JSON that json_extract() can read
    scope = con.execute(
        "SELECT json_extract(draw_params, '$.scope') FROM review").fetchone()[0]
    con.close()
    assert json.loads(raw)["pool_n"] == 123
    assert json.loads(hraw)["seed"] == 0
    assert scope == "all"
    h = reviews.get_history(**CLIP)[-1]
    assert h["draw_params"]["status"] == "not-reviewed"


def test_draw_params_never_wiped_but_history_exact(db):
    """A save without draw_params keeps the stored value and records None in history."""
    save = _save_clip()
    save(verdict="accept", draw_params={"scope": "all", "seed": 7})
    save(verdict="reject")
    con = _raw(db)
    raw = con.execute("SELECT draw_params FROM review").fetchone()[0]
    con.close()
    assert raw is not None
    assert [h["draw_params"] for h in reviews.get_history(**CLIP)] == \
        [{"scope": "all", "seed": 7}, None]


def test_invalid_draw_params_rejected(db):
    with pytest.raises(ValueError):
        # a list on purpose, to check set_verdict rejects a non-dict at run time
        reviews.set_verdict(**CLIP, common_name="x", confidence=0.5, verdict="accept",
                            draw_params=["not", "a", "dict"])  # pyright: ignore[reportArgumentType]
    with pytest.raises(ValueError):
        reviews.set_verdict(**CLIP, common_name="x", confidence=0.5, verdict="accept",
                            draw_params={"bad": object()})   # not JSON-serialisable
    assert verdict_of(**CLIP) == "not-reviewed"


# --- Synonym re-keys -----------------------------------------------------------
# init_db() re-keys verdicts under a synonym to the canonical name (synonyms.csv).
def test_synonym_rekey_moves_verdicts_to_canonical(db, synonym_table):
    kw = WindowKey(profile="birds", deployment_id=LOC_1,
                   file="20240913_010101.WAV", start_s=10.0)
    reviews.set_verdict(**kw, scientific_name="Calyptorhynchus funereus",
                        common_name="Yellow-tailed Black-Cockatoo", confidence=0.8,
                        verdict="reject")
    reviews.init_db()  # applies the synonyms.csv re-keys
    assert verdict_of(**kw, scientific_name="Calyptorhynchus funereus") == "not-reviewed"
    assert verdict_of(**kw, scientific_name="Zanda funerea") == "reject"
    reviews.init_db()                                   # idempotent
    assert verdict_of(**kw, scientific_name="Zanda funerea") == "reject"


def test_synonym_rekey_collision_keeps_canonical(db, synonym_table):
    # the same window has a verdict under the canonical name and under its synonym
    kw = WindowKey(profile="birds", deployment_id=LOC_1,
                   file="20240913_020202.WAV", start_s=12.0)
    reviews.set_verdict(**kw, scientific_name="Zanda funerea",
                        common_name="Yellow-tailed Black Cockatoo", confidence=0.99,
                        verdict="accept")
    reviews.set_verdict(**kw, scientific_name="Calyptorhynchus funereus",
                        common_name="Yellow-tailed Black-Cockatoo", confidence=0.8,
                        verdict="reject")
    reviews.init_db()
    assert verdict_of(**kw, scientific_name="Zanda funerea") == "accept"
    assert verdict_of(**kw, scientific_name="Calyptorhynchus funereus") == "not-reviewed"
    assert reviews.verdict_counts_by_sci("birds", None).get("Zanda funerea") == {"accept": 1}


def test_verdict_counts_do_not_cross_credit_between_detectors(db):
    # one clip window with a birds verdict and a frogs verdict
    common = ClipWindow(deployment_id=LOC_1, file="dawn.WAV",
                        start_s=39.0, confidence=0.9)
    reviews.set_verdict(profile="birds", scientific_name="Acanthiza reguloides",
                        common_name="Buff-rumped Thornbill", verdict="accept", **common)
    reviews.set_verdict(profile="frogs", scientific_name="Crinia signifera",
                        common_name="Common Eastern Froglet", verdict="reject", **common)
    birds = reviews.verdict_counts_by_sci("birds")
    frogs = reviews.verdict_counts_by_sci("frogs")
    assert birds.get("Acanthiza reguloides") == {"accept": 1}
    assert "Crinia signifera" not in birds
    assert frogs.get("Crinia signifera") == {"reject": 1}
    assert "Acanthiza reguloides" not in frogs


# --- Review-store indexes ------------------------------------------------------
# The species pages query the store by (scientific_name, reviewer_id, profile).

def _index_names(path) -> set[str]:
    """Index names in the SQLite file at *path*, without the automatic primary-key indexes."""
    import sqlite3
    con = sqlite3.connect(path)
    try:
        return {r[0] for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type='index' AND sql IS NOT NULL")}
    finally:
        con.close()


def test_fresh_db_has_the_species_indexes(review_dir):
    reviews.init_db()
    names = _index_names(review_dir / "reviews.sqlite")
    assert {"idx_review_sci", "idx_hist_sci"} <= names


def _plan_of(monkeypatch, db, table, call):
    """The query plan of the SELECT on *table* that *call* runs, with the parameters it
    bound."""
    import sqlite3
    seen = []

    class Recording(sqlite3.Connection):
        def execute(self, sql, params=()):
            seen.append((sql, list(params)))
            return super().execute(sql, params)

    real = sqlite3.connect
    with monkeypatch.context() as m:
        m.setattr(reviews.sqlite3, "connect",
                  lambda *a, **k: real(*a, factory=Recording, **k))
        call()
    (sql, params), = [q for q in seen if f"FROM {table} " in q[0]]
    con = sqlite3.connect(db / "reviews.sqlite")
    try:
        return " | ".join(r[3] for r in con.execute("EXPLAIN QUERY PLAN " + sql, params))
    finally:
        con.close()


def test_reviewed_verdicts_plan_uses_the_species_index(db, monkeypatch):
    reviews.set_verdict(**CLIP, common_name="Buff-rumped Thornbill",
                        confidence=0.63, verdict="accept")
    plan = _plan_of(monkeypatch, db, "review", lambda: reviews.reviewed_verdicts(
        scientific_name="Acanthiza reguloides", profiles=["birds", "perch"]))
    assert "idx_review_sci" in plan, plan


# --- bulk lookups (one query for a page's worth of rows) ------------------------

def test_reviews_for_keys_matches_get_review_row_for_row(db):
    common = ClipWindow(deployment_id=LOC_1, file="dawn.WAV",
                        start_s=39.0, confidence=0.9)
    reviews.set_verdict(profile="birds", scientific_name="Acanthiza reguloides",
                        common_name="Buff-rumped Thornbill", verdict="accept",
                        remarks="clear call", annotations=["distant"], **common)
    reviews.set_verdict(profile="frogs", scientific_name="Crinia signifera",
                        common_name="Common Eastern Froglet", verdict="reject",
                        **common)
    keys = [
        ("birds", LOC_1, "dawn.WAV", 39000, "Acanthiza reguloides"),
        ("frogs", LOC_1, "dawn.WAV", 39000, "Crinia signifera"),
        # no review row: another species in the same window
        ("birds", LOC_1, "dawn.WAV", 39000, "Gymnorhina tibicen"),
        # no review row: the same species at another start
        ("birds", LOC_1, "dawn.WAV", 99000, "Acanthiza reguloides"),
    ]
    got = reviews.reviews_for_keys(keys)
    assert set(got) == set(keys)
    for (prof, dep, file, sms, sci) in keys:
        want = reviews.get_review(profile=prof, deployment_id=dep, file=file,
                                  start_s=sms / 1000.0, scientific_name=sci)
        assert got[(prof, dep, file, sms, sci)] == want, (prof, sci, sms)


def test_reviews_for_keys_handles_no_keys(db):
    assert reviews.reviews_for_keys([]) == {}


def test_human_rows_for_windows_matches_the_single_window_call(db, monkeypatch):
    monkeypatch.setattr(reviews, "_now", lambda: "2026-01-01T00:00:00+00:00")
    dep = LOC_1
    reviews.add_human_detection(
        deployment_id=dep, file="dawn.WAV", start_s=39.0, end_s=42.0,
        scientific_name="Ninox connivens", common_name="Barking Owl",
        site="site-a", location="loc-1", source_profile="birds")
    reviews.add_human_detection(
        deployment_id=dep, file="dawn.WAV", start_s=39.0, end_s=42.0,
        scientific_name="Gymnorhina tibicen", common_name="Australian Magpie",
        site="site-a", location="loc-1", source_profile="birds")
    reviews.add_human_detection(
        deployment_id=dep, file="dusk.WAV", start_s=5.0, end_s=8.0,
        scientific_name="Ninox connivens", common_name="Barking Owl",
        site="site-a", location="loc-1", source_profile="birds")
    windows = [(dep, "dawn.WAV", 39000), (dep, "dusk.WAV", 5000),
               (dep, "dawn.WAV", 99000)]  # a window with no human rows
    got = reviews.human_rows_for_windows(windows)
    assert set(got) == set(windows)
    for (d, f, sms) in windows:
        assert got[(d, f, sms)] == reviews.human_rows_for_window(d, f, sms / 1000.0)
    assert [r["scientific_name"] for r in got[(dep, "dawn.WAV", 39000)]] == [
        "Gymnorhina tibicen", "Ninox connivens"]  # same created_at, so scientific_name order
    assert got[(dep, "dawn.WAV", 99000)] == []


def test_human_rows_for_windows_handles_no_windows(db):
    assert reviews.human_rows_for_windows([]) == {}
