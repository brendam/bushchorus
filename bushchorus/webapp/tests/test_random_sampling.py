"""The species page's Random mode: the preset order served, the draw from menu and the
"counts" mark on rows."""
from __future__ import annotations

import re

import pytest
from fastapi.testclient import TestClient

from webapp import db, order, reviews, settings
from webapp.tests._helpers import LOC_1, draw_stamp

from .conftest import make_store

_SCI = "Pardalotus punctatus"


@pytest.fixture
def two_store(tmp_path, monkeypatch, review_dir, neutral_deployments):
    """Birds and perch stores, each with 200 detections of one species on the same 3 s
    windows across ten files, so every window is a shared cell."""
    paths = {}
    for prof in ("birds", "perch"):
        p = tmp_path / f"{prof}.sqlite"
        make_store(p, [
            {"deployment_id": LOC_1, "file": f"r-{j // 20}.WAV",
             "start_s": float(j * 3), "end_s": float(j * 3 + 3),
             "scientific_name": _SCI, "common_name": "Spotted Pardalote"}
            for j in range(200)])
        paths[prof] = p
    # every other profile maps to a missing path, which connect() reads as no store
    monkeypatch.setattr(settings.config, "db_path",
                        lambda profile: paths.get(profile, tmp_path / f"no-{profile}.sqlite"))
    cls_csv = tmp_path / "species_class.csv"
    cls_csv.write_text(f"scientific_name,class\n{_SCI},bird\n")
    monkeypatch.setattr(settings.config, "species_class_path", lambda: cls_csv)
    db._species_class.cache_clear()
    order._class_frame_cached.cache_clear()
    reviews.init_db()
    yield paths
    db._species_class.cache_clear()
    order._class_frame_cached.cache_clear()


@pytest.fixture
def rnd_client(two_store):
    from webapp.app import app
    with TestClient(app) as c:
        yield c


_SP = "/species/Spotted%20Pardalote?cls=bird&scope=all"
_ARTICLE = re.compile(
    r'<article class="clip" data-profile="([^"]+)" data-mode="[^"]*"\s+data-draw="[^"]*"\s+'
    r'data-deployment="[^"]+" data-file="([^"]+)"\s+data-start="([^"]+)"')


def _served(html: str) -> list[tuple[str, str, float]]:
    return [(d, f, float(s)) for d, f, s in _ARTICLE.findall(html)]


def _save(det, file, start_s, verdict):
    reviews.set_verdict(profile=det, deployment_id=LOC_1, file=file, start_s=start_s,
                        scientific_name=_SCI, common_name="Spotted Pardalote",
                        confidence=0.9, verdict=verdict)


def test_random_mode_serves_the_order_and_moves_on_after_a_save(rnd_client):
    st = order.ClassState("bird", None)
    want = [(d, f, ms / 1000) for d, _dep, f, ms in st.next_clips(_SCI, ["birds"], 5)]
    html = rnd_client.get(f"{_SP}&mode=random:birds&n=5").text
    assert _served(html) == want
    # A fresh request serves the same clips: the order does not change between presses.
    assert _served(rnd_client.get(f"{_SP}&mode=random:birds&n=5").text) == want
    _save(*want[0], "accept")
    assert _served(rnd_client.get(f"{_SP}&mode=random:birds&n=5").text)[:4] == want[1:]


def test_random_mode_offers_the_next_clips_and_all_mode_pages(rnd_client):
    html = rnd_client.get(f"{_SP}&mode=random:birds&n=5").text
    m = re.search(r'<a class="next-clips" href="([^"]+)"', html)
    assert m, "a Random page ends with a next-clips link"
    assert m.group(1) == (
        "/species/Spotted%20Pardalote?cls=bird&scope=all&sort=frequency&mode=random:birds&n=5")
    assert 'class="next-clips"' not in rnd_client.get(f"{_SP}&mode=all&n=5").text
    for det, _dep, f, ms in order.ClassState("bird", None).next_clips(_SCI, ["birds"], 5):
        _save(det, f, ms / 1000, "accept")
    # The link reloads the same address, which now serves the clips after those.
    assert _served(rnd_client.get(m.group(1)).text)


def test_a_verdict_further_down_the_order_is_skipped_when_reached(rnd_client):
    st = order.ClassState("bird", None)
    first = [(d, f, ms / 1000) for d, _dep, f, ms in st.next_clips(_SCI, ["birds"], 5)]
    _save(*first[2], "reject")
    served = _served(rnd_client.get(f"{_SP}&mode=random:birds&n=4").text)
    assert served == [first[0], first[1], first[3], first[4]]


def test_draw_from_one_detector_or_all_interleaved(rnd_client):
    html = rnd_client.get(f"{_SP}&mode=random").text
    assert 'name="mode"' in html and 'value="random:birds"' in html
    assert 'value="random:perch"' in html
    only = _served(rnd_client.get(f"{_SP}&mode=random:perch&n=20").text)
    assert only and {d for d, _f, _s in only} == {"perch"}
    html = rnd_client.get(f"{_SP}&mode=random&n=20").text
    pooled = _served(html)
    # Shared cells: the perch clip is the card and the birds clip on the same window is
    # its own line, and the page is still full.
    assert len(pooled) == 20 and {d for d, _f, _s in pooled} == {"perch"}
    assert html.count('class="corow crossgrid own contained"') == 20


def test_random_mode_stamps_the_salt_and_reports_the_clips_needed(rnd_client):
    html = rnd_client.get(f"{_SP}&mode=random&n=20").text
    draw = draw_stamp(html)
    assert draw["order_salt"] == reviews.order_salt() and draw["pool_n"] == 400
    assert "an estimated 40 still to review" in html      # two pilots of 20
    assert 'class="rp-stage"' in html and "(pilot of 20)" in html


def test_the_count_stops_being_an_estimate_once_the_pilot_fixes_a_total(rnd_client):
    for det, _dep, f, ms in order.ClassState("bird", None).next_clips(_SCI, ["birds"], 20):
        _save(det, f, ms / 1000, "accept")
    html = rnd_client.get(f"{_SP}&mode=random:birds&n=20").text
    assert "still to review" in html and "an estimated" not in html
    html = rnd_client.get(f"{_SP}&mode=random&n=20").text   # perch is still in its pilot
    assert "an estimated" in html


def test_a_row_in_its_own_sample_is_marked_counts(rnd_client):
    html = rnd_client.get(f"{_SP}&mode=random:perch&n=1").text
    # The birds detection on the same window shares the perch clip's number, so it heads
    # the birds order too.
    assert 'class="counts-tag"' in html
    # The 25th birds clip of the order is beyond the pilot: no mark on its row.
    st = order.ClassState("bird", None)
    pool = st.pool("birds", _SCI)
    assert pool is not None
    key = st.cf.frame.index[pool.positions[24]]
    assert st.in_sample("birds", _SCI, LOC_1, str(key[3]), int(key[4])) is False


def test_the_status_filter_belongs_to_the_all_mode(rnd_client):
    html = rnd_client.get(f"{_SP}&mode=random&status=accept").text
    assert 'name="status"' not in html.split('class="randomctl"')[-1].split("</form>")[0]
    assert _served(html)                      # the filter is ignored, the order is served
    html = rnd_client.get(f"{_SP}&mode=all").text
    assert '<option value="" selected' in html


def _birds_plan() -> order.Plan:
    pool = order.ClassState("bird", None).pool("birds", _SCI)
    assert pool is not None
    return pool.plan


def test_random_keeps_serving_after_the_figure_is_finished(rnd_client):
    """Random mode serves the next clips of the order after the precision estimate is finished.
    A verdict on them extends the unbroken run past the planned total."""
    verified = 0
    while not _birds_plan().finished:
        served = order.ClassState("bird", None).next_clips(_SCI, ["birds"], 20)
        for det, _dep, f, ms in served:
            _save(det, f, ms / 1000, "accept")
        verified += len(served)
    assert 20 <= verified < 60
    html = rnd_client.get(f"{_SP}&mode=random:birds&n=20").text
    assert "Finished ✓" in html
    served = _served(html)
    assert len(served) == 20
    assert "The precision estimate is finished, no more random clips needed" in html
    assert 'class="next-clips"' in html
    # The finished dialog opens on load from data-finished, in Random mode only.
    assert 'class="finished-notice" data-finished="BirdNET 2.4"' in html
    assert 'data-finished=""' in rnd_client.get(f"{_SP}&mode=all&n=20").text
    for mode, drawn in (("random", ""), ("random:perch", "perch")):
        page = rnd_client.get(f"{_SP}&mode={mode}&n=20").text
        assert f'data-finished="BirdNET 2.4" data-drawfrom="{drawn}"' in page
    rows = {d: (done, int(more)) for done, d, more in re.findall(
        r'<p class="rp-row (done)?" data-detector="(\w+)"[^>]*data-more="(\d+)"', html)}
    assert rows["birds"] == ("done", 0)
    assert rows["perch"][0] == "" and rows["perch"][1] > 0
    # The clips served are the next of the order, so a verdict on them extends the run.
    st = order.ClassState("bird", None)
    assert [(d, f, ms / 1000) for d, _dep, f, ms in st.next_clips(_SCI, ["birds"], 20)] == served
    for det, _dep, f, ms in st.next_clips(_SCI, ["birds"], 20):
        _save(det, f, ms / 1000, "accept")
    assert _birds_plan().run == verified + 20


def test_random_ends_only_when_every_clip_has_a_verdict(rnd_client):
    for det, f, ms in [(d, f, ms) for d, _dep, f, ms
                       in order.ClassState("bird", None).next_clips(_SCI, ["birds"], 200)]:
        _save(det, f, ms / 1000, "accept")
    html = rnd_client.get(f"{_SP}&mode=random:birds&n=20").text
    assert not _served(html)
    assert html.count("The precision estimate is finished, no more random clips needed") == 1
    assert 'class="clips-empty"' not in html
    assert 'class="next-clips"' not in html


def test_in_sample_many_matches_in_sample_line_by_line(rnd_client):
    st = order.ClassState("bird", None)
    pool = st.pool("birds", _SCI)
    assert pool is not None
    idx = st.cf.frame.index
    keys = [tuple(idx[p]) for p in pool.positions[:30]]
    keys.append(("birds", _SCI, LOC_1, "nowhere.WAV", 0))      # no such row
    many = st.in_sample_many(keys)
    # The oracle is the frame and the pool directly, not in_sample(), which delegates.
    expected = []
    for key in keys:
        p = st.pool(key[0], key[1])
        pos = int(st.cf.positions([key])[0])
        expected.append(None if p is None or pos < 0 or not st.in_scope[pos]
                        else p.in_sample(float(st.cf.u[pos])))
    assert many == expected
    assert True in many and False in many and many[-1] is None


def test_period_labels_come_from_the_frame_and_match_the_per_clip_rule(rnd_client):
    st = order.ClassState("bird", None)
    pool = st.pool("birds", _SCI)
    assert pool is not None
    got = pool.period_labels()
    # The oracle is the per-clip rule: each clip's deployment and date through period_of.
    periods = order.deployment_periods()
    deps = st.cf.deployment[pool.positions]
    days = st.cf.frame["date"].to_numpy()[pool.positions]
    want = []
    for dep, day in zip(deps, days, strict=True):
        per = order.period_of(str(dep), order._parse_date(day), periods)
        loc = db.humanise_location(str(dep))
        want.append(f"{loc} {order.period_label(*per)}" if per else f"{loc} undated")
    assert list(got) == want and len(set(want)) >= 1
    # The frame holds one label per row, so a second pool reads the same array.
    assert len(st.cf.period_labels()) == len(st.cf.frame)
    assert st.cf.period_labels() is st.cf.period_labels()


def test_index_shows_clips_needed_until_the_pilot_is_complete(rnd_client):
    def cell():
        html = rnd_client.get("/?cls=bird&scope=all").text
        m = re.search(r'data-detector="birds">200(?:<span class="([^"]+)"\s+title="([^"]+)">'
                      r'([^<]+)</span>)?</td>', html)
        assert m is not None
        return m.groups()

    clips = [(d, f, ms / 1000) for d, _dep, f, ms
             in order.ClassState("bird", None).next_clips(_SCI, ["birds"], 20)]
    assert cell() == (None, None, None)
    _save(*clips[0], "accept")
    assert cell() == ("dp provisional", "19 more random clips needed before a precision "
                      "estimate is shown", "19 more")
    assert 'class="rp-precision provisional"' in rnd_client.get(_SP).text
    for c in clips[1:19]:
        _save(*c, "accept")
    assert cell()[1:] == ("1 more random clip needed before a precision estimate is shown",
                          "1 more")
    _save(*clips[19], "accept")
    assert cell()[2].endswith("%")
