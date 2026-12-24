#!/usr/bin/env python
"""Vocal repertoire breadth per species, from the `type` field of its Xeno-canto recordings.

Ranks the species in reference_sources.csv by Shannon entropy over their vocalisation
categories, to show which need more than the default --clips reference clips in
step06_reference_calls.py. Entropy rises with the number of recordings, so compare species
with similar n_recordings. Results and caveats: docs/reference-calls.md, the repertoire
survey section.

Writes reports/<profile>/xc_repertoire.csv. Raw responses are cached per species
(xc_api.survey_raw_dir) and reused unless --refresh is given.

Usage:
  python xc_repertoire_survey.py                                 # birds
  python xc_repertoire_survey.py --refresh                       # re-query Xeno-canto
  python xc_repertoire_survey.py --species "<scientific name>"
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import sys
import time
import urllib.parse
from collections import Counter
from pathlib import Path

BIRDNET = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BIRDNET))
sys.path.insert(0, str(BIRDNET / "scripts"))

import config  # noqa: E402
import netfetch  # noqa: E402
import references  # noqa: E402
import xc_api  # noqa: E402
from taxonomy import load_aliases, resolve_search_name  # noqa: E402
from user_agent import UA  # noqa: E402

XENO_CANTO_API = xc_api.XENO_CANTO_API
REQUEST_GAP_S = 1.0
MIN_COUNTRY_RECORDINGS = 10  # below this, the global result replaces the country's one
MIN_RECORDINGS = 20          # below this, breadth is unmeasured (sufficient = "no")
# Pages of 100 recordings fetched per query. n_recordings counts only these.
MAX_PAGES = 3

categorise = references.categorise
GENERIC = references.GENERIC_CATEGORIES



def entropy_bits(counts: Counter) -> float:
    """Shannon entropy, in bits, of a category distribution."""
    total = sum(counts.values())
    if total <= 0:
        return 0.0
    return -sum((n / total) * math.log2(n / total) for n in counts.values() if n)


def fetch_raw(scientific_name: str, api_key: str, cache: Path, refresh: bool,
              aliases: dict | None = None) -> dict | None:
    """One species' Xeno-canto payload, from *cache* unless *refresh*, else fetched and saved there.
    A failed fetch returns a payload with an `error` key and leaves *cache* unchanged."""
    cache.parent.mkdir(parents=True, exist_ok=True)
    if cache.exists() and not refresh:
        try:
            return json.loads(cache.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            pass                                  # an unreadable cache is fetched again
    # Xeno-canto indexes some species under an older name than the Perch label. Queried by
    # the Perch label, such a species returns no recordings.
    search_name = resolve_search_name(scientific_name, aliases or {})
    gen, _, sp = search_name.partition(" ")
    if not sp:
        return None

    def get_page(query: str, page: int) -> dict:
        url = (f"{XENO_CANTO_API}?query={urllib.parse.quote(query)}"
               f"&key={api_key}&per_page=100&page={page}")
        data = netfetch.get_json(url, headers=UA, timeout=60)
        time.sleep(REQUEST_GAP_S)
        return data

    payload = None
    for scope, query in xc_api.scoped_queries(gen, sp, config.XC_COUNTRY):
        try:
            data = get_page(query, 1)
            recs = list(data.get("recordings") or [])
            try:
                n_pages = min(int(data.get("numPages") or 1), MAX_PAGES)
            except (TypeError, ValueError):
                n_pages = 1
            for page in range(2, n_pages + 1):
                recs.extend(get_page(query, page).get("recordings") or [])
        except Exception as exc:
            # A country-scope failure must not fall through to the global query: the row
            # would read as global.
            print(f"    ! {scientific_name} ({scope}): {exc}")
            return {"recordings": [], "error": f"{type(exc).__name__}: {exc}",
                    "_scope": scope, "_query": query}
        data["recordings"] = recs
        data["_scope"] = scope
        data["_query"] = query
        data["_pages_fetched"] = n_pages
        payload = data
        if len(recs) >= MIN_COUNTRY_RECORDINGS:
            break
    tmp = cache.with_suffix(".json.part")
    tmp.write_text(json.dumps(payload), encoding="utf-8")
    tmp.replace(cache)
    return payload


def summarise(scientific_name: str, payload: dict) -> dict:
    recs = payload.get("recordings") or []
    raw_types = [(r.get("type") or "").strip().lower() for r in recs]
    cat_counts: Counter = Counter()
    uncategorised = 0
    for rt in raw_types:
        cats = categorise(rt)
        if not cats:
            uncategorised += 1
            continue
        for c in cats:
            cat_counts[c] += 1
    n = len(recs)
    error = payload.get("error", "")
    specific = sorted(c for c in cat_counts if c not in GENERIC)
    modal = max(cat_counts.values()) / sum(cat_counts.values()) if cat_counts else 0.0
    try:
        n_total = int(payload.get("numRecordings") or n)
    except (TypeError, ValueError):
        n_total = n
    return {
        "scientific_name": scientific_name,
        "scope": payload.get("_scope", ""),
        "n_recordings": n,
        "n_total": n_total,               # the query's match count, before MAX_PAGES
        "n_raw_types": len(set(t for t in raw_types if t)),
        "categories": " | ".join(sorted(cat_counts)),
        "n_categories": len(cat_counts),
        "n_specific": len(specific),
        "specific_categories": " | ".join(specific),
        "modal_share": f"{modal:.3f}",
        "entropy_bits": f"{entropy_bits(cat_counts):.3f}",
        "uncategorised": uncategorised,
        "sufficient": "error" if error else ("yes" if n >= MIN_RECORDINGS else "no"),
        "error": error,
    }


FIELDS = ["scientific_name", "common_name", "scope", "n_recordings", "n_total",
          "n_raw_types", "n_categories", "n_specific", "categories",
          "specific_categories", "modal_share", "entropy_bits", "uncategorised",
          "sufficient", "error"]


def main() -> None:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--profile", default=config.DEFAULT_PROFILE, choices=list(config.PROFILES))
    ap.add_argument("--refresh", action="store_true",
                    help="re-query Xeno-canto even when a cached raw response exists")
    ap.add_argument("--species", help="only this scientific name (for a pilot run)")
    args = ap.parse_args()

    api_key = config.XENO_CANTO_API_KEY
    if not api_key:
        sys.exit("XENO_CANTO_API_KEY is not set — this survey needs the XC v3 API "
                 "(the keyless GBIF path carries no `type` metadata).")

    src = config.reports_dir(args.profile) / "reference_sources.csv"
    if not src.exists():
        sys.exit(f"no species list at {src} — run step06_reference_calls.py first")
    with src.open(newline="", encoding="utf-8") as fh:
        species = {r["scientific_name"]: r.get("common_name", "")
                   for r in csv.DictReader(fh) if r.get("scientific_name")}
    if args.species:
        species = {k: v for k, v in species.items() if k == args.species}

    aliases = load_aliases(config.name_aliases_path())
    raw_dir = xc_api.survey_raw_dir(args.profile)
    print(f"surveying {len(species)} species (raw → {raw_dir})…")
    rows = []
    for i, (sci, common) in enumerate(sorted(species.items()), 1):
        payload = fetch_raw(sci, api_key, raw_dir / f"{references.safe(sci)}.json",
                            args.refresh, aliases)
        if payload is None:
            continue
        row = summarise(sci, payload)
        row["common_name"] = common
        rows.append(row)
        print(f"  [{i:>3}/{len(species)}] {common[:28]:<28} n={row['n_recordings']:>3} "
              f"cats={row['n_categories']} H={row['entropy_bits']}")

    out = config.reports_dir(args.profile) / "xc_repertoire.csv"
    with out.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(sorted(rows, key=lambda r: -float(r["entropy_bits"])))
    print(f"\n→ {out}")

    judged = [r for r in rows if r["sufficient"] == "yes"]
    print(f"{len(judged)}/{len(rows)} species have >= {MIN_RECORDINGS} recordings "
          f"(the rest are unmeasured, not simple)")
    print("\nbroadest repertoires (by entropy over normalised categories):")
    for r in sorted(judged, key=lambda r: -float(r["entropy_bits"]))[:15]:
        print(f"  {r['common_name'][:30]:<30} H={r['entropy_bits']:>6} "
              f"n={r['n_recordings']:>3} cats={r['n_categories']} "
              f"[{r['specific_categories']}]")


if __name__ == "__main__":
    main()
