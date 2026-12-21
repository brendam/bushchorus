"""Tests for the link checker in deploy/walk_site.py."""
from __future__ import annotations

from pathlib import Path

import pytest

from webapp import db, settings
from webapp.tests._helpers import load_module_at

ws = load_module_at(Path(__file__).resolve().parents[1] / "deploy" / "walk_site.py",
                    "walk_site_script")
BASE = "http://app"


@pytest.fixture
def walked(client, monkeypatch):
    monkeypatch.setattr(settings, "PUBLIC_URL", "https://public.example")
    monkeypatch.setattr(ws, "BASE", BASE)
    for name in ("internal_pages", "internal_assets", "external_links", "link_sources"):
        monkeypatch.setattr(ws, name, type(getattr(ws, name))())
    fetched = []

    def fetch(url, method="GET", timeout=30):
        fetched.append(url)
        if not url.startswith(BASE):
            return 200, "text/html", b"", None
        r = client.get(url[len(BASE):])
        return r.status_code, r.headers.get("content-type"), r.content, None

    monkeypatch.setattr(ws, "fetch", fetch)
    monkeypatch.setattr(ws.time, "sleep", lambda s: None)
    ws.walk()
    return fetched


def test_walk_fetches_every_class_and_sort(walked):
    pages = {u for u, _s, _e in ws.internal_pages}
    for cls in db.classes_with_data():
        assert f"{BASE}/?cls={cls}" in pages
        assert f"{BASE}/api/charts/index?cls={cls}" in ws.internal_assets
        for sort in db.SORTS:
            assert any(u.startswith(f"{BASE}/?cls={cls}&") and u.endswith(f"sort={sort}")
                       for u in pages)
    assert any("/species/" in u for u in pages)
    assert all(s == 200 for _u, s, _e in ws.internal_pages)
    assert all(s == 200 for s, _e in ws.internal_assets.values())


def test_walk_leaves_the_copy_links_out(walked):
    assert not any(u.startswith("https://public.example") for u in walked)
