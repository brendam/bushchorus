#!/usr/bin/env python
"""One Creative Commons photo per detected species, for the review app's species page.

For each name from candidate_names(), tries the English Wikipedia page image, an
iNaturalist observation photo, a Wikimedia Commons search and the iNaturalist taxon photo,
in that order, then an iNaturalist search on the common name. Only CC0, CC BY and CC BY-SA
are accepted. NC, ND, GFDL and public-domain marks are refused.

Writes `_PHOTO_<species>_<source>.jpg` and `_PHOTO_source.txt` into each species folder
under clips/<profile>/, and the credits into reports/<profile>/photo_sources.csv. A
`_PHOTO_*` file already in a species folder, one chosen by hand included, is kept unless
--force.

Usage:
  python step08_species_photos.py                         # birds
  python step08_species_photos.py --profile frogs
  python step08_species_photos.py --species "<scientific name>" --force
"""
from __future__ import annotations

import argparse
import re
import sqlite3
import sys
import time
import traceback
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import config
import netfetch
import photo_assets
from references import safe
from user_agent import UA

WIKI = "https://en.wikipedia.org/w/api.php"
COMMONS = "https://commons.wikimedia.org/w/api.php"
INAT = "https://api.inaturalist.org/v1"
THUMB_W = 320

# The licence rule as patterns for license_ok(), over a source's free-text licence name.
_ACCEPT_RE = re.compile(r"\b(cc0|cc[\s-]*by(?![\s-]*(nc|nd))(?:[\s-]*sa)?)\b", re.I)
_REJECT_RE = re.compile(r"\b(nc|nd|gfdl|fair use|all rights)\b", re.I)


def candidate_names(scientific_name: str) -> list[str]:
    """The binomials to search for, from a scientific name that may join two with "or"
    ('Litoria ewingii or verreauxii'). A genus-only 'sp' or 'spp' name is dropped."""
    names: list[str] = []
    genus = None
    for part in re.split(r"\bor\b", scientific_name):
        toks = part.split()
        if not toks:
            continue
        if toks[0][:1].isupper() and len(toks) >= 2:
            genus = toks[0]
            names.append(f"{toks[0]} {toks[1]}")
        elif genus and toks[0][:1].islower():       # a bare epithet takes the genus before it
            names.append(f"{genus} {toks[0]}")
    out: list[str] = []
    for n in names:
        if re.search(r"\bspp?\.?$", n, re.I):         # drop a genus-only "sp"/"spp" name
            continue
        if n not in out:
            out.append(n)
    return out


def license_ok(text: str) -> bool:
    if not text:
        return False
    if _REJECT_RE.search(text):
        return False
    return bool(_ACCEPT_RE.search(text))


def get_json(url: str, retries: int = 4):
    return netfetch.get_json(url, headers=UA, retries=retries)


def _strip_html(s: str) -> str:
    return re.sub(r"<[^>]+>", "", s or "").strip()


def wikipedia_photo(scientific_name: str):
    """The page image of the English Wikipedia article titled *scientific_name*, from Commons at
    THUMB_W pixels wide, or None."""
    q = urllib.parse.urlencode({
        "action": "query", "format": "json", "redirects": 1,
        "titles": scientific_name, "prop": "pageimages", "piprop": "name"})
    pages = get_json(f"{WIKI}?{q}").get("query", {}).get("pages", {})
    fname = next((p.get("pageimage") for p in pages.values() if p.get("pageimage")),
                 None)
    if not fname:
        return None
    cq = urllib.parse.urlencode({
        "action": "query", "format": "json", "titles": f"File:{fname}",
        "prop": "imageinfo", "iiprop": "url|extmetadata", "iiurlwidth": THUMB_W})
    cpages = get_json(f"{COMMONS}?{cq}").get("query", {}).get("pages", {})
    info = next((p["imageinfo"][0] for p in cpages.values() if p.get("imageinfo")),
                None)
    if not info:
        return None
    meta = info.get("extmetadata", {})
    lic = (meta.get("LicenseShortName", {}).get("value", "") or
           meta.get("License", {}).get("value", ""))
    if not license_ok(lic):
        return None
    return {
        "image_url": info.get("thumburl") or info.get("url"),
        "license": lic,
        "author": _strip_html(meta.get("Artist", {}).get("value", "")) or "Unknown",
        "source": "Wikimedia",
        "page_url": info.get("descriptionurl", ""),
    }


def commons_image_search(name: str):
    """The first JPEG or PNG with an accepted licence in a Wikimedia Commons file search for
    *name*, in search rank order, or None."""
    q = urllib.parse.urlencode({
        "action": "query", "format": "json", "generator": "search",
        "gsrsearch": name, "gsrnamespace": "6", "gsrlimit": "10",
        "prop": "imageinfo", "iiprop": "url|extmetadata|mediatype",
        "iiurlwidth": THUMB_W})
    pages = get_json(f"{COMMONS}?{q}").get("query", {}).get("pages", {})
    for p in sorted(pages.values(), key=lambda x: x.get("index", 999)):
        info = (p.get("imageinfo") or [None])[0]
        if not info:
            continue
        # Raster images only (MediaWiki mediatype BITMAP). A search can return an audio
        # file's icon, a video or a drawing.
        if info.get("mediatype") != "BITMAP":
            continue
        url = info.get("thumburl") or info.get("url") or ""
        if not url.split("?")[0].lower().endswith((".jpg", ".jpeg", ".png")):
            continue
        meta = info.get("extmetadata", {})
        lic = (meta.get("LicenseShortName", {}).get("value", "") or
               meta.get("License", {}).get("value", ""))
        if not license_ok(lic):
            continue
        return {
            "image_url": url, "license": lic,
            "author": _strip_html(meta.get("Artist", {}).get("value", "")) or "Unknown",
            "source": "Commons", "page_url": info.get("descriptionurl", ""),
        }
    return None


def inat_observation_photo(query: str):
    """A photo under an accepted licence from the top-voted research-grade iNat observations
    of *query*, from the INAT_PLACE_ID place first, then worldwide."""
    res = get_json(
        f"{INAT}/taxa?q={urllib.parse.quote(query)}&rank=species"
    ).get("results", [])
    taxon = next((r for r in res if r.get("name", "").lower() == query.lower()),
                 res[0] if res else None)
    if not taxon:
        return None
    places = [f"&place_id={config.INAT_PLACE_ID}"] if config.INAT_PLACE_ID else []
    for place in places + [""]:
        url = (f"{INAT}/observations?taxon_id={taxon['id']}&photos=true"
               "&photo_license=cc0,cc-by,cc-by-sa&quality_grade=research"
               f"&order_by=votes&order=desc&per_page=5{place}")
        for o in get_json(url).get("results", []):
            for ph in o.get("photos", []):
                lic = ph.get("license_code") or ""
                if not license_ok(lic) or not ph.get("url"):
                    continue
                return {
                    "image_url": ph["url"].replace("square", "medium"),
                    "license": lic,
                    "author": ph.get("attribution", ""),
                    "source": "iNat-obs",
                    "page_url": f"https://www.inaturalist.org/observations/{o['id']}",
                }
    return None


def inat_photo(scientific_name: str):
    """The iNaturalist taxon's default photo when its licence is accepted, or None."""
    res = get_json(
        f"{INAT}/taxa?q={urllib.parse.quote(scientific_name)}&rank=species"
    ).get("results", [])
    taxon = next((r for r in res if r.get("name", "").lower() == scientific_name.lower()),
                 res[0] if res else None)
    if not taxon:
        return None
    photo = (taxon.get("default_photo") or {})
    url = photo.get("medium_url") or photo.get("url")
    lic = photo.get("license_code") or ""
    if not url or not license_ok(lic):
        return None
    return {
        "image_url": url.replace("square", "medium"),
        "license": lic,
        "author": photo.get("attribution", ""),
        "source": "iNat",
        "page_url": f"https://www.inaturalist.org/taxa/{taxon['id']}",
    }


def find_photo(scientific_name: str, common_name: str):
    """The first photo with an accepted licence, over every candidate name and source in
    order, or None."""
    sources = (wikipedia_photo, inat_observation_photo, commons_image_search,
               inat_photo)
    for name in candidate_names(scientific_name):
        for fn in sources:
            try:
                p = fn(name)
                if p and p.get("image_url"):
                    return p
            except Exception as e:
                print(f"     ({fn.__name__} failed for {name!r}: {e})")
    # Then an iNaturalist observation searched by common name.
    try:
        return inat_observation_photo(common_name)
    except Exception as e:
        print(f"     (inat_observation_photo failed for {common_name!r}: {e})")
        return None


def photo_suffix(url: str) -> str:
    """The image file extension named by *url*, `.jpg` when it names none."""
    ext = Path(urllib.parse.urlparse(url).path).suffix.lower()
    return ext if ext in (".jpg", ".jpeg", ".png", ".webp") else ".jpg"


def save_photo(folder: Path, scientific_name: str, common_name: str, ph: dict) -> Path:
    """Save *ph*'s image as the species photo in *folder* and write its `_PHOTO_source.txt`.

    The existing photo is removed only after the new image has downloaded."""
    folder.mkdir(parents=True, exist_ok=True)
    outp = folder / f"_PHOTO_{safe(scientific_name)}_{ph['source']}{photo_suffix(ph['image_url'])}"
    tmp = outp.with_name(outp.name + ".part")
    netfetch.download_file(ph["image_url"], tmp, headers=UA, max_mb=25,
                           allow_prefixes=("image/",))
    # The review app serves the first `_PHOTO_*` image it finds, so only the new one may remain.
    for old in folder.glob("_PHOTO_*"):
        if old != tmp:
            old.unlink()
    tmp.replace(outp)
    (folder / "_PHOTO_source.txt").write_text(
        f"Species: {common_name} ({scientific_name})\n"
        f"Source: {ph['source']}\n"
        f"Licence: {ph['license']}\n"
        f"Author: {ph['author']}\n"
        f"Page: {ph.get('page_url','')}\n", encoding="utf-8")
    return outp


def main():
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--profile", default=config.DEFAULT_PROFILE,
                    choices=list(config.PROFILES))
    ap.add_argument("--force", action="store_true",
                    help="refetch even if a _PHOTO_* already exists")
    ap.add_argument("--species", help="only this scientific name")
    args = ap.parse_args()

    db_path = config.db_path(args.profile)
    clips_root = config.clips_dir(args.profile)
    if not db_path.exists():
        sys.exit(f"No {db_path} — run step03_aggregate.py --profile {args.profile} first.")
    con = sqlite3.connect(db_path)
    species = con.execute(
        "SELECT DISTINCT scientific_name, common_name FROM detections "
        "ORDER BY common_name").fetchall()
    if args.species:
        species = [(s, c) for s, c in species if s.lower() == args.species.lower()]
    print(f"{len(species)} species; photos from Wikimedia (iNat fallback), "
          "open licences only\n")

    manifest = []
    got = missing = 0
    for sci, common in species:
        folder = clips_root / safe(sci)
        if folder.exists() and any(folder.glob("_PHOTO_*")) and not args.force:
            print(f"  ✓ {common:28} (photo exists — not overwritten)")
            continue
        try:
            ph = find_photo(sci, common)
            if not ph or not ph.get("image_url"):
                print(f"  ✗ {common:28} no open-licensed photo found")
                missing += 1
                continue
            outp = save_photo(folder, sci, common, ph)
            manifest.append({"common_name": common, "scientific_name": sci,
                             "source": ph["source"], "license": ph["license"],
                             "author": ph["author"],
                             "page_url": ph.get("page_url", ""),
                             "file": outp.name})
            print(f"  ✓ {common:28} [{ph['source']:9}] {ph['license'][:18]:18} {outp.name}")
            got += 1
            time.sleep(1.0)
        except Exception as e:
            print(f"  ✗ {common:28} ERROR: {e}")
            traceback.print_exc()
            missing += 1

    if manifest:
        out = config.reports_dir(args.profile) / "photo_sources.csv"
        # Merged into the existing rows by scientific name. The webapp reads its photo
        # credits from this file.
        n = photo_assets.write_photo_manifest(out, manifest)
        print(f"\nwrote attribution for {n} species to {out}")
    print(f"\ndownloaded {got}, missing {missing}")


if __name__ == "__main__":
    main()
