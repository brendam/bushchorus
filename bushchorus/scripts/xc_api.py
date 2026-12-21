"""Xeno-canto API v3 client shared by the reference-call scripts.

When a caller passes a raw directory, each response body is written there before it is
parsed, and a stored URL has its API key redacted. Also holds record normalisation, the v3
candidate search and the survey raw directory.
"""
from __future__ import annotations

import datetime as _dt
import sys
import time
import urllib.parse
from collections.abc import Sequence
from pathlib import Path

BIRDNET = Path(__file__).resolve().parents[1]
if str(BIRDNET) not in sys.path:
    sys.path.insert(0, str(BIRDNET))
if str(BIRDNET / "scripts") not in sys.path:
    sys.path.insert(0, str(BIRDNET / "scripts"))

import config  # noqa: E402
import netfetch  # noqa: E402
import reference_ranking  # noqa: E402
from references import safe  # noqa: E402
from user_agent import UA  # noqa: E402

XENO_CANTO_API = "https://xeno-canto.org/api/3/recordings"

# The directory in each profile's reports directory where xc_repertoire_survey.py writes
# one raw response per species.
SURVEY_RAW_DIRNAME = "xc-raw"


def survey_raw_dir(profile: str) -> Path:
    """The survey raw-response directory for *profile*."""
    return config.reports_dir(profile) / SURVEY_RAW_DIRNAME


# ────────────────────────────────── record normalisation ───────────────────────────────

def normalise_record(r: dict, *, in_country: bool | None = None) -> dict:
    """A Xeno-canto API v3 recording as the candidate dict reference_ranking sorts.
    *in_country* is the scope of the query that found it. Unset, it comes from the
    record's `cnt`."""
    if in_country is None:
        in_country = (bool(config.XC_COUNTRY)
                      and (r.get("cnt") or "").strip().lower() == config.XC_COUNTRY)
    return {
        "audio_url": r.get("file"),
        "id": str(r.get("id") or "rec"),
        "type": (r.get("type") or "").lower(),
        "q": r.get("q") or "",
        "length_s": _length_seconds(r.get("length")),
        "also": [a for a in (r.get("also") or []) if a],
        "playback": (r.get("playback-used") or "").lower(),
        "recordist": r.get("rec") or "",
        "license": r.get("lic") or "",
        "common": r.get("en") or "",
        "rmk": r.get("rmk") or "",
        # XC's strings as sent. reference_ranking._locality_rank parses them and ranks
        # a blank or unparseable pair as unknown distance.
        "lat": r.get("lat"),
        "lon": r.get("lon"),
        "loc": r.get("loc") or "",
        "in_country": in_country,
        "source": "XC",
    }


def _length_seconds(s) -> int:
    """XC's colon-separated `length` in seconds, or 10 ** 6 when it will not parse.
    The sentinel matches the unknown-length default in reference_ranking._quality_key."""
    try:
        sec = 0
        for part in str(s).split(":"):
            sec = sec * 60 + int(part)
        return sec
    except (ValueError, AttributeError):
        return 10 ** 6


# ────────────────────────────────── fetching and the v3 candidate search ───────────────
#
# step06_reference_calls.py imports get_json and _fetch_raw.


def get_json(url: str, retries: int = 4):
    return netfetch.get_json(url, headers=UA, retries=retries)


def _fetch_raw(url: str, raw_dir: Path | None, name: str, tag: str, query: str = ""):
    """get_json(*url*), with the response body, or the error of a failed request, written to
    *raw_dir* when one is given. *name* is the name sent in the query, after alias resolution."""
    if raw_dir is None:
        return get_json(url)
    path = Path(raw_dir) / f"{safe(name)}__{tag}.json"
    stamp = _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")
    try:
        data = get_json(url)
    except Exception as e:
        netfetch.write_raw_json(path, {"error": repr(e),
                                       "_url": netfetch.redact_key(url),
                                       "_fetched_at": stamp})
        raise
    body = dict(data) if isinstance(data, dict) else {"_body": data}
    body["_url"] = netfetch.redact_key(url)
    body["_fetched_at"] = stamp
    if query:
        body["_query"] = query
    netfetch.write_raw_json(path, body)
    return data


def scoped_queries(gen: str, sp: str, country: str) -> list[tuple[str, str]]:
    """Xeno-canto queries for a species as (scope, query) pairs: *country* first when set,
    then "global"."""
    base = f"gen:{gen} sp:{sp}"
    scopes = []
    if country:
        cnt = f'"{country}"' if " " in country else country
        scopes.append((country, f"{base} cnt:{cnt}"))
    scopes.append(("global", base))
    return scopes


def xeno_canto_v3_reference(scientific_name: str, api_key: str,
                            *, raw_dir: Path | None = None,
                            sites: Sequence[reference_ranking.Site] = ()) -> list[dict]:
    """Xeno-canto API v3 recordings of *scientific_name* as ranked candidates, best first,
    nearer *sites* first among equals. The global query runs only when the country query
    finds no recording with audio."""
    gen, _, sp = scientific_name.partition(" ")
    if not sp:
        return []
    candidates: list[dict] = []
    country = config.XC_COUNTRY
    for scope, query in scoped_queries(gen, sp, country):
        url = (f"{XENO_CANTO_API}?query={urllib.parse.quote(query)}"
               f"&key={api_key}&per_page=100")
        tag = f"xc-v3-{safe(scope)}"
        recordings = _fetch_raw(url, raw_dir, scientific_name, tag,
                                query=query).get("recordings", [])
        time.sleep(1.0)
        for r in recordings:
            if not r.get("file"):
                continue
            candidates.append(normalise_record(r, in_country=scope != "global"))
        if candidates:
            break
    candidates = reference_ranking.rank_candidates(candidates, sites)
    for c in candidates:
        xc = f"XC{c['id']}"
        c["obs_url"] = f"https://xeno-canto.org/{c['id']}"
        c["attribution"] = f"{c['recordist']} (Xeno-canto {xc}), {c['license']}"
        c["region"] = country.title() if c["in_country"] else "global"
    return candidates
