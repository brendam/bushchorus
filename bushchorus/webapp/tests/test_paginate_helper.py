"""Tests for app._paginate(), the species page's page-number and cursor slicing."""
from __future__ import annotations

import pytest

from webapp import app as appmod
from webapp import db


@pytest.fixture(autouse=True)
def _simple_sort_key(monkeypatch):
    """Pool rows are ints, each keyed by a one-element tuple, the shape _encode_cursor
    serialises."""
    monkeypatch.setattr(db, "clip_sort_key", _key)


def _key(row):
    return (row,)


def _cursor(row):
    return appmod._encode_cursor(_key(row))


def _paginate(pool, n, page=1, after="", before=""):
    return appmod._paginate(pool, n, page, after, before)


def test_first_page_slices_from_the_start():
    cands, pg = _paginate(list(range(10)), 3)
    assert cands == [0, 1, 2]
    assert pg["page"] == 1 and pg["pages"] == 4 and pg["total"] == 10
    assert pg["has_prev"] is False and pg["has_next"] is True
    assert pg["prev_cursor"] == ""
    assert pg["next_cursor"] == _cursor(2)


def test_numeric_page_offsets_by_n():
    cands, pg = _paginate(list(range(10)), 3, page=3)
    assert cands == [6, 7, 8]
    assert pg["page"] == 3 and pg["has_prev"] is True and pg["has_next"] is True
    assert pg["prev_cursor"] == _cursor(6)


def test_after_cursor_starts_past_that_key():
    cands, pg = _paginate(list(range(10)), 3, after=_cursor(2))
    assert cands == [3, 4, 5]
    assert pg["page"] == 2


def test_after_cursor_on_a_key_no_longer_in_the_pool():
    # the page starts at the first key after the cursor's, which is absent from the pool
    cands, _ = _paginate([0, 1, 3, 4, 5, 6], 3, after=_cursor(2))
    assert cands == [3, 4, 5]


def test_before_cursor_backs_up_one_page():
    cands, pg = _paginate(list(range(10)), 3, before=_cursor(6))
    assert cands == [3, 4, 5]  # the page ends before the cursor's key
    assert pg["has_prev"] is True


def test_before_cursor_clamps_at_the_start():
    cands, pg = _paginate(list(range(10)), 3, before=_cursor(1))
    assert cands == [0, 1, 2]  # the page fills to n from the start
    assert pg["has_prev"] is False and pg["prev_cursor"] == ""


def test_past_the_end_page_clamps_to_the_last_page():
    cands, pg = _paginate(list(range(10)), 3, page=99)
    assert cands == [9]
    assert pg["page"] == 4 and pg["pages"] == 4
    assert pg["has_next"] is False and pg["next_cursor"] == ""


def test_after_cursor_past_the_end_clamps_too():
    cands, pg = _paginate(list(range(10)), 3, after=_cursor(99))
    assert cands == [9] and pg["page"] == 4


def test_empty_pool_reports_one_empty_page():
    cands, pg = _paginate([], 3, page=5)
    assert cands == []
    assert pg == {"page": 1, "pages": 1, "total": 0, "has_prev": False,
                  "has_next": False, "prev_cursor": "", "next_cursor": ""}


def test_exactly_one_full_page_has_no_next():
    cands, pg = _paginate([0, 1, 2], 3)
    assert cands == [0, 1, 2]
    assert pg["pages"] == 1 and pg["has_next"] is False and pg["next_cursor"] == ""


def test_after_wins_over_before_when_both_are_given():
    cands, _ = _paginate(list(range(10)), 3,
                         after=_cursor(2),
                         before=_cursor(9))
    assert cands == [3, 4, 5]
