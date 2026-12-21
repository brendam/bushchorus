from __future__ import annotations

from datetime import date, timedelta

from webapp import thin_snapshots


def test_plan_keeps_30_nights_then_one_a_week_then_one_a_month():
    today = date(2026, 11, 13)
    nights = [today - timedelta(days=n) for n in range(300)]
    others = ["reviews-2026-03-01T101500.123456.sqlite",
              "reviews-premigrate-v13-20260301T000000.sqlite",
              "reviews-2026-13-45.sqlite", "migration.log"]
    names = [f"reviews-{d.isoformat()}.sqlite" for d in nights] + others

    keep, remove = thin_snapshots.plan(names, today)

    assert sorted(keep + remove) == sorted(names[:300])
    kept = sorted(date.fromisoformat(n[8:18]) for n in keep)
    recent = [d for d in kept if (today - d).days < 30]
    weekly = [d for d in kept if 30 <= (today - d).days < 182]
    monthly = [d for d in kept if (today - d).days >= 182]
    assert len(recent) == 30
    weeks = [d.isocalendar()[:2] for d in weekly]
    assert len(weeks) == len(set(weeks)) == len({d.isocalendar()[:2] for d in nights
                                                 if 30 <= (today - d).days < 182})
    months = [(d.year, d.month) for d in monthly]
    assert len(months) == len(set(months)) == len({(d.year, d.month) for d in nights
                                                   if (today - d).days >= 182})
