#!/usr/bin/env python
"""Fetch reference recordings for every species in a profile's detections store.

With config.XENO_CANTO_API_KEY set, up to --clips Xeno-canto recordings per species come
from its API v3, spread across call type and recordist. Without the key, or when v3 finds
nothing, one recording comes from Xeno-canto's records on GBIF, else from iNaturalist,
whose research grade checks the observation's species while its sound may be incidental.
Reviewers' verdicts in reference_rejects.csv drop (reject) or pin (keep) a recording. A
species that already has a reference is skipped unless --force.

Writes the `_REFERENCE_*` clips and their credits into each species folder under
clips/<profile>/, reference_sources.csv and the raw API bodies under reports/<profile>/,
and the common names it finds to config.species_common_path().

Usage:
  python step06_reference_calls.py                                  # birds
  python step06_reference_calls.py --profile perch --skip-covered
  python step06_reference_calls.py --species "<scientific name>" --force --audition 3
  python step06_reference_calls.py --check-verdicts
"""
from __future__ import annotations

import argparse
import re
import shutil
import sqlite3
import sys
import tempfile
import time
import traceback
import urllib.parse
from collections.abc import Callable, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import audio_validate
import config
import netfetch
import references
import xc_api
from reference_audition import (
    AUDITION_LOG_NAME,
    audition,
    classifiers_for_audition,
    detector_for_taxon,
    load_species_class,
)
from reference_ranking import (
    Site,
    _type_rank,
    select_diverse,
    sites_in_stores,
)
from reference_verdicts import (
    check_provenance,
    load_verdicts,
    pins_from,
    rejects_from,
    report_provenance,
    split_pinned,
)
from references import safe, write_clip_credits, write_manifest, write_sidecar
from taxonomy import (
    load_aliases,
    merge_common_lookup,
    needs_common,
    read_common_lookup,
    resolve_search_name,
    write_common_lookup,
)
from xc_api import _fetch_raw

INAT = "https://api.inaturalist.org/v1"
GBIF = "https://api.gbif.org/v1"
XENO_CANTO_DATASET = "b1047888-ae52-4179-9dd5-5448ea342a24"  # GBIF's dataset key for Xeno-canto


def _inat_places() -> list[str]:
    """The iNat observation query suffixes in search order: the INAT_PLACE_ID place when
    set, then worldwide."""
    return ([f"&place_id={config.INAT_PLACE_ID}"] if config.INAT_PLACE_ID else []) + [""]


def xeno_canto_reference(scientific_name: str, *, raw_dir: Path | None = None):
    """The best Xeno-canto recording for *scientific_name* from GBIF's occurrence records, or None.
    Needs no API key. The recording type is GBIF's `behavior` field, ranked on _type_rank."""
    match = _fetch_raw(f"{GBIF}/species/match?name={urllib.parse.quote(scientific_name)}",
                       raw_dir, scientific_name, "gbif-match")
    key = match.get("usageKey")
    if not key or match.get("matchType") == "HIGHERRANK":
        return None
    candidates = []
    scopes = ([(config.COUNTRY_CODE, f"&country={config.COUNTRY_CODE}")]
              if config.COUNTRY_CODE else [])
    scopes.append(("global", ""))
    for scope, country in scopes:
        url = (f"{GBIF}/occurrence/search?taxonKey={key}&mediaType=Sound"
               f"&datasetKey={XENO_CANTO_DATASET}&limit=30{country}")
        tag = f"gbif-occurrence-{scope.lower()}"
        for o in _fetch_raw(url, raw_dir, scientific_name, tag).get("results", []):
            snd = [m for m in o.get("media", []) if m.get("type") == "Sound"
                   and m.get("identifier")]
            if not snd:
                continue
            beh = o.get("behavior")
            rtype = (beh[0] if isinstance(beh, list) and beh else beh) or ""
            rtype = str(rtype).lower()
            candidates.append({
                "audio_url": snd[0]["identifier"],
                "license": snd[0].get("license", ""),
                "recordist": snd[0].get("rightsHolder") or snd[0].get("creator") or "",
                "ref": o.get("references", ""),
                "country": o.get("country", ""),
                "type": rtype,
                "in_country": bool(country),
                "common": o.get("vernacularName", ""),   # fills a missing common name
            })
        if candidates:
            break
    if not candidates:
        return None
    candidates.sort(key=lambda c: _type_rank(c["type"]))
    best = candidates[0]
    xc_id = ""
    m = re.search(r"(XC\d+)", best["ref"] or best["audio_url"])
    if m:
        xc_id = m.group(1)
    best["source"] = "XC"
    best["id"] = xc_id[2:] if xc_id.startswith("XC") else (xc_id or "rec")
    best["obs_url"] = best["ref"]
    best["attribution"] = f"{best['recordist']} (Xeno-canto {xc_id}), {best['license']}"
    best["region"] = config.COUNTRY_CODE if best["in_country"] else "global"
    return best


def inat_reference(scientific_name: str, *, raw_dir: Path | None = None):
    """The top-voted research-grade iNat observation sound for *scientific_name*, from the
    INAT_PLACE_ID place first, then worldwide. The taxon is the exact name match, else the
    search's first result."""
    taxa_url = f"{INAT}/taxa?q={urllib.parse.quote(scientific_name)}&rank=species"
    res = _fetch_raw(taxa_url, raw_dir, scientific_name, "inat-taxa").get("results", [])
    tid = next((r["id"] for r in res if r.get("name", "").lower() == scientific_name.lower()),
               res[0]["id"] if res else None)
    if not tid:
        return None
    for place in _inat_places():
        url = (f"{INAT}/observations?taxon_id={tid}&sounds=true"
               f"&quality_grade=research&order_by=votes&order=desc&per_page=1{place}")
        tag = (f"inat-observations-place{config.INAT_PLACE_ID}" if place
               else "inat-observations-global")
        r = _fetch_raw(url, raw_dir, scientific_name, tag).get("results", [])
        if r and r[0].get("sounds"):
            o = r[0]
            return {
                "audio_url": o["sounds"][0].get("file_url"),
                "license": o.get("license_code", ""),
                "source": "iNat", "id": str(o["id"]),
                "type": "obs-audio",
                "obs_url": f"https://www.inaturalist.org/observations/{o['id']}",
                "attribution": o["sounds"][0].get("attribution", ""),
                "region": ((config.COUNTRY_CODE or f"iNat place {config.INAT_PLACE_ID}")
                           if place else "global"),
            }
    return None


def find_references(scientific_name: str, top_n: int = 1,
                    rejects: AbstractSet[tuple[str, str]] = frozenset(),
                    pins: Sequence[tuple[str, str]] = (),
                    raw_dir: Path | None = None,
                    sites: Sequence[Site] = ()) -> list[dict]:
    """Up to *top_n* reference recordings for *scientific_name*, best first, rejects removed.
    From the Xeno-canto API v3 when config.XENO_CANTO_API_KEY is set, *pins* first and
    nearer *sites* first among equals, else one from GBIF or iNaturalist. *raw_dir* and
    *sites* are passed on only when set, so a stub fetcher need not take them."""
    raw_kw = {"raw_dir": raw_dir} if raw_dir is not None else {}
    v3_kw: dict[str, Any] = {**raw_kw, **({"sites": sites} if sites else {})}

    def kept(c) -> bool:
        # Verdict ids are strings from the CSV, so a candidate's id is compared as a string.
        return (c.get("source", ""), str(c.get("id", ""))) not in rejects

    pins = [p for p in pins if p not in rejects]      # a reject overrides a keep
    if config.XENO_CANTO_API_KEY:
        try:
            cands = [c for c in xc_api.xeno_canto_v3_reference(
                scientific_name, config.XENO_CANTO_API_KEY, **v3_kw) if kept(c)]
            if cands:
                want = max(1, top_n)
                pinned, absent = split_pinned(cands, pins)
                for src, rid in absent:
                    print(f"     (⚠ pinned {src}{rid} is no longer offered by the source — "
                          f"the verdict on it cannot be honoured)")
                if len(pinned) > want:
                    print(f"     (⚠ {len(pinned)} pins for {want} slot(s) — keeping the "
                          f"first {want}; raise --clips to hold them all)")
                    pinned = pinned[:want]
                keys = {(c.get("source", ""), str(c.get("id", ""))) for c in pinned}
                rest = [c for c in cands
                        if (c.get("source", ""), str(c.get("id", ""))) not in keys]
                # Pins take the first slots, and select_diverse fills the rest spread across
                # call type and recordist.
                chosen = pinned + select_diverse(rest, want - len(pinned), seed=pinned)
                if pinned:
                    print(f"     ({len(pinned)} pinned by a review verdict)")
                return chosen
        except Exception as e:
            print(f"     (xeno-canto v3 lookup failed: {e})")
    ref = None
    try:
        ref = xeno_canto_reference(scientific_name, **raw_kw)      # keyless GBIF fallback
    except Exception as e:
        print(f"     (xeno-canto/GBIF lookup failed: {e})")
    if ref and kept(ref):
        return [ref]
    try:
        ref = inat_reference(scientific_name, **raw_kw)
    except Exception as e:
        print(f"     (iNaturalist lookup failed: {e})")
        return []
    return [ref] if ref and kept(ref) else []


def covered_elsewhere(scientific_name: str, profile: str,
                      species_class: dict[str, str]) -> str | None:
    """The profile ranked ahead of *profile* in its class (config.CLASS_DETECTORS) that
    already has reference audio for *scientific_name*, or None."""
    cls = species_class.get(scientific_name) or config.DEFAULT_CLASS
    order = config.CLASS_DETECTORS.get(cls, ())
    for p in order:
        if p == profile:
            return None                 # nothing above us in this class
        if references.reference_audio(config.clips_dir(p) / safe(scientific_name)):
            return p
    return None


@dataclass(frozen=True)
class RunContext:
    """Per-run settings and lookups that fetch_species() reads for every species."""
    profile: str
    clips_root: Path
    force: bool
    clips: int
    audition: int
    skip_covered: bool
    aliases: dict
    rejects: set
    pins: dict
    species_class: dict
    pick_detector: Callable
    check_log: Path
    quarantine: Path
    raw_dir: Path
    audition_log: Path
    sites: tuple[Site, ...] = ()


@dataclass
class SpeciesResult:
    """fetch_species()'s outcome for one species, which main() tallies."""
    scientific_name: str
    common_name: str
    status: str                 # "fetched" | "exists" | "covered" | "missing" | "error"
    row: dict | None = None                      # the manifest row, only when "fetched"
    checks: list = field(default_factory=list)   # CheckResult, one per fetched clip
    auditioned: int = 0                          # candidates sent through the pool
    resolved_common: str | None = None           # the top reference's common name


def fetch_species(ctx: RunContext, scientific_name: str, common_name: str) -> SpeciesResult:
    """Fetch one species' reference clips into its folder, with their credits and sidecar,
    and return what happened."""
    checks: list = []
    auditioned = 0
    resolved_common: str | None = None
    if ctx.skip_covered:
        has_it = covered_elsewhere(scientific_name, ctx.profile, ctx.species_class)
        if has_it:
            return SpeciesResult(scientific_name, common_name, "covered")
    folder = ctx.clips_root / safe(scientific_name)
    folder.mkdir(parents=True, exist_ok=True)
    if references.reference_audio(folder) and not ctx.force:
        print(f"  ✓ {common_name:28} (reference exists)")
        return SpeciesResult(scientific_name, common_name, "exists")
    # Candidates are downloaded to temporary directories outside the project tree.
    # The species folder receives only the clips that are kept.
    pool = Path(tempfile.mkdtemp(prefix="audition-")) if ctx.audition else None
    stage = Path(tempfile.mkdtemp(prefix="reference-"))
    try:
        # --audition N fetches N candidates for each clip kept.
        top_n = ctx.clips * ctx.audition if ctx.audition else ctx.clips
        sci_pins = ctx.pins.get(scientific_name, [])
        refs = find_references(resolve_search_name(scientific_name, ctx.aliases), top_n=top_n,
                               rejects=ctx.rejects, pins=sci_pins, raw_dir=ctx.raw_dir,
                               sites=ctx.sites)
        if not refs:
            print(f"  ✗ {common_name:28} no reference audio found")
            return SpeciesResult(scientific_name, common_name, "missing", checks=checks,
                                 auditioned=auditioned)
        if pool is not None:
            # Score the candidates with the species' detectors and keep ctx.clips of them,
            # pins first (reference_audition.audition).
            auditioned += len(refs)
            refs = audition(pool, scientific_name, refs, ctx.clips,
                            ctx.pick_detector(scientific_name) or classifiers_for_audition(),
                            pins=sci_pins, scores_log=ctx.audition_log,
                            profile=ctx.profile,
                            search_name=resolve_search_name(scientific_name, ctx.aliases))
            if not refs:
                print(f"  ✗ {common_name:28} audition returned nothing")
                return SpeciesResult(scientific_name, common_name, "missing", checks=checks,
                                     auditioned=auditioned)
        # A species whose store name is its scientific name takes the top reference's common
        # name (needs_common).
        if needs_common(common_name, scientific_name) and refs[0].get("common"):
            resolved_common = refs[0]["common"]
        first = None
        first_ref: dict | None = None
        kept: list[Path] = []
        clip_credits: list[dict] = []
        for i, ref in enumerate(refs, 1):
            url = ref.get("audio_url")
            if not url:
                continue
            ext = (url.split("?")[0].rsplit(".", 1)[-1] or "mp3").lower()
            if ext not in ("mp3", "wav", "m4a", "ogg", "flac"):
                ext = "mp3"
            outp = stage / (f"_REFERENCE_{safe(scientific_name)}"
                            f"_{ref['source']}{ref['id']}_{i}.{ext}")
            local = ref.get("_local")
            if local is not None and Path(local).exists():
                # An auditioned clip is moved from the pool. shutil.move, because the pool
                # can be on another volume, where os.replace fails.
                shutil.move(str(local), str(outp))
            else:
                try:
                    netfetch.download_file(url, outp, headers=xc_api.UA, max_mb=25)
                except Exception as e:
                    print(f"     (clip {i} download failed: {e})")
                    continue
                finally:
                    time.sleep(1.0)    # pause between downloads, after a failure too
            # The audio gate (audio_validate) renames the clip to match its bytes and measures
            # it. A silent clip is refused and quarantined, a clipped one kept and flagged.
            chk = audio_validate.validate_saved_audio(
                outp, clip_id=str(ref.get("id", "")), source=ref.get("source", ""),
                scientific_name=scientific_name, profile=ctx.profile,
                quarantine_dir=ctx.quarantine)
            audio_validate.append_check_row(ctx.check_log, chk)
            checks.append(chk)
            if not chk.accepted:
                # A refused clip is in the quarantine and gets no credit row.
                print(f"     (clip {i} REFUSED: {chk.verdict} — {chk.note})")
                continue
            outp = chk.path or outp     # byte-sniffing may have changed the name
            if chk.flagged:
                print(f"     (clip {i} {chk.verdict}, kept for ears: "
                      f"peak {audio_validate.peak_str(chk)} dB)")
            elif chk.renamed_from:
                print(f"     (clip {i} {chk.note})")
            first = first or outp
            first_ref = first_ref or ref
            kept.append(outp)
            # Xeno-canto's terms require each displayed recording to show its own recordist,
            # licence and catalogue number.
            clip_credits.append({"file": outp.name,
                                 "attribution": ref.get("attribution", ""),
                                 "license": ref.get("license", ""),
                                 "record": ref.get("obs_url", ""),
                                 "source": ref.get("source", "")})
        if not first or first_ref is None:
            print(f"  ✗ {common_name:28} no reference audio downloaded")
            return SpeciesResult(scientific_name, common_name, "missing", checks=checks,
                                 auditioned=auditioned,
                                 resolved_common=resolved_common)
        # A re-fetch replaces the old clips only once a new clip has passed the audio check.
        for old in folder.glob("_REFERENCE_*"):
            old.unlink()
        for path in kept:
            shutil.move(str(path), str(folder / path.name))
        first = folder / first.name
        # write_clip_credits() keeps only the rows whose clip is in the folder and returns
        # their count.
        saved = write_clip_credits(folder, clip_credits)
        row = {"common_name": common_name, "scientific_name": scientific_name,
               "source": first_ref["source"], "type": first_ref.get("type", ""),
               "region": first_ref.get("region", ""),
               "record": first_ref.get("obs_url", ""),
               "license": first_ref.get("license", ""),
               "attribution": first_ref.get("attribution", ""),
               "file": first.name, "n_clips": str(saved)}
        write_sidecar(folder, row)
        print(f"  ✓ {common_name:28} [{first_ref['source']:4} {first_ref.get('type','')[:4]:4} "
              f"{first_ref.get('region','')[:6]:6}] {saved} clip(s) {first.name}")
        return SpeciesResult(scientific_name, common_name, "fetched", row=row, checks=checks,
                             auditioned=auditioned, resolved_common=resolved_common)
    except Exception as e:
        print(f"  ✗ {common_name:28} ERROR: {e}")
        traceback.print_exc()
        return SpeciesResult(scientific_name, common_name, "error", checks=checks,
                             auditioned=auditioned, resolved_common=resolved_common)
    finally:
        shutil.rmtree(stage, ignore_errors=True)
        if pool is not None:
            shutil.rmtree(pool, ignore_errors=True)   # losing candidates are discarded


def main():
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--profile", default=config.DEFAULT_PROFILE,
                    choices=list(config.PROFILES),
                    help="which detected species to fetch references for (%(choices)s)")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--species", help="only this scientific name")
    ap.add_argument("--species-file",
                    help="only the scientific names listed in this file (one per line, "
                         "'#' comments ignored). Lets a caller target a precomputed subset "
                         "— e.g. perch species NOT already covered by birds/frogs — so a "
                         "--force refresh skips redundant overlap. Combines with --species.")
    ap.add_argument("--clips", type=int, default=3,
                    help="reference clips per species to keep (XC API v3 only; the "
                         "keyless GBIF/iNat fallback always yields 1)")
    ap.add_argument("--audition", type=int, default=0, metavar="N",
                    help="screen candidates before keeping them: fetch N× --clips of them, "
                         "score each with BirdNET/VicFrogNET, and prefer the ones a "
                         "detector actually hears (metadata rank breaks ties, and fills "
                         "the quota if too few are heard). Costs N× the downloads, so it's "
                         "opt-in — use it for species whose references sound wrong.")
    ap.add_argument("--skip-covered", action="store_true",
                    help="skip a species a HIGHER-priority profile in its class already has "
                         "a reference for (config.CLASS_DETECTORS: birds/frogs rank ahead of "
                         "perch). The webapp serves assets from the first profile that has "
                         "them, so those clips are never served.")
    ap.add_argument("--check-verdicts", action="store_true",
                    help="don't fetch; check each row of reference_rejects.csv against the "
                         "clip on disk and report whether the audio it was given to is "
                         "still there. A verdict keys on the XC number alone, so it "
                         "silently transfers when the audio behind that number changes.")
    args = ap.parse_args()

    db_path = config.db_path(args.profile)
    clips_root = config.clips_dir(args.profile)
    verdicts = load_verdicts(config.reference_rejects_path())
    # Each verdict is checked against its clip on disk, in this profile's tree and then the
    # other profiles'.
    checked = check_provenance(verdicts, [clips_root] + [config.clips_dir(p)
                                                         for p in config.PROFILES
                                                         if p != args.profile])
    if args.check_verdicts:
        report_provenance(checked)
        return
    if not db_path.exists():
        sys.exit(f"No {db_path} — run step03_aggregate.py --profile {args.profile} first.")
    con = sqlite3.connect(db_path)
    try:
        species = con.execute(
            "SELECT DISTINCT scientific_name, common_name FROM detections "
            "ORDER BY common_name").fetchall()
    finally:
        con.close()
    if args.species:
        species = [(s, c) for s, c in species if s.lower() == args.species.lower()]
    if args.species_file:
        wanted = {ln.strip().lower() for ln in
                  Path(args.species_file).read_text(encoding="utf-8").splitlines()
                  if ln.strip() and not ln.lstrip().startswith("#")}
        species = [(s, c) for s, c in species if s.lower() in wanted]
        print(f"(restricted to {len(species)} of {len(wanted)} listed species "
              f"from {args.species_file})")
    print(f"{len(species)} species; reference calls from Xeno-canto (iNat fallback)\n")

    aliases = load_aliases(config.name_aliases_path())
    rejects = rejects_from(verdicts)
    # A keep whose clip is mismatched or missing is left out of the pins, and each is
    # reported below unless a reject for the same recording overrides it.
    pins = pins_from(verdicts, checked=checked)
    if rejects:
        print(f"({len(rejects)} recording(s) rejected by hand will be skipped)")
    if pins:
        n = sum(len(v) for v in pins.values())
        print(f"({n} recording(s) pinned by a keep verdict across {len(pins)} species)")
    stale = [r for r in checked if r["status"] in ("mismatch", "missing")
             and r["verdict"] == "keep" and (r["source"], str(r["id"])) not in rejects]
    for r in stale:
        print(f"  ⚠ pin NOT honoured — {r['source']}{r['id']} ({r['scientific_name']}): "
              f"{r['message']}")
    unknown = [r for r in checked if r["status"] == "unknown" and r["verdict"] == "keep"]
    if unknown:
        print(f"  ⚠ {len(unknown)} keep verdict(s) have no record of what was heard, so "
              f"they pin unverified — run --check-verdicts")
    common_path = config.species_common_path()
    common_lookup = read_common_lookup(common_path)
    resolved_common: dict[str, str] = {}

    # Loaded on every run: --skip-covered and the audition's detector choice both read it.
    species_class = load_species_class(config.species_class_path())
    pick_detector = detector_for_taxon(species_class, classifiers_for_audition())

    # The audio gate's check log gets a row per fetched clip, refused ones included. The
    # quarantine is outside clips/, where a refused `_REFERENCE_*` file would be served.
    check_log = config.reports_dir(args.profile) / audio_validate.CHECK_LOG_NAME
    quarantine = (config.LOCAL / audio_validate.QUARANTINE_DIRNAME / args.profile)
    checks: list = []

    # Every API response body is written here before it is parsed (xc_api._fetch_raw).
    raw_dir = config.reports_dir(args.profile) / "reference-raw"

    # Deployment sites from every profile's detections store.
    # A deployment that only one detector processed is still a site for every profile's species.
    sites = tuple(sites_in_stores(config.db_path(p) for p in config.PROFILES))
    print(f"({len(sites)} deployment site(s) for the locality tie-breaker)")

    # The audition's scores, a row per candidate per detector, appended on each run.
    audition_log = config.reports_dir(args.profile) / AUDITION_LOG_NAME
    auditioned = 0

    ctx = RunContext(profile=args.profile, clips_root=clips_root, force=args.force,
                     clips=args.clips, audition=args.audition,
                     skip_covered=args.skip_covered, aliases=aliases, rejects=rejects,
                     pins=pins, species_class=species_class,
                     pick_detector=pick_detector, check_log=check_log,
                     quarantine=quarantine, raw_dir=raw_dir,
                     audition_log=audition_log, sites=sites)

    manifest = []
    skipped: set[str] = set()
    got = missing = covered = 0
    for sci, common in species:
        res = fetch_species(ctx, sci, common)
        if res.status == "covered":
            covered += 1
        elif res.status == "exists":
            skipped.add(sci)        # write_manifest keeps its row
        elif res.status == "fetched":
            got += 1
            manifest.append(res.row)
        else:                       # "missing" and "error" are counted together
            missing += 1
        checks.extend(res.checks)
        auditioned += res.auditioned
        if res.resolved_common:
            resolved_common[sci] = res.resolved_common

    out = config.reports_dir(args.profile) / "reference_sources.csv"
    n = write_manifest(out, manifest, skipped, clips_root)
    if n:
        print(f"\nwrote attribution for {n} species to {out}")
    if resolved_common:
        merged = merge_common_lookup(common_lookup, resolved_common)
        write_common_lookup(common_path, merged)
        print(f"resolved {len(resolved_common)} common name(s) -> {common_path}")
    print(f"\ndownloaded {got}, missing {missing}"
          + (f", skipped {covered} already covered by a higher-priority profile"
             if covered else ""))
    if checks:
        print(audio_validate.summarise(checks) + f" -> {check_log}")
    if auditioned:
        print(f"audition scores -> {audition_log}")


if __name__ == "__main__":
    main()
