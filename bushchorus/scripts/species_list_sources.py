#!/usr/bin/env python
"""Species-list sources for the Perch allowlist builder (perch_build_allowlist.py).

Each source_* function returns a set of binomials: ALA and iNaturalist occurrence records
near a point (at or above a count floor), the BirdNET range list, the VicFrogNET
labels, and a curated file. normalise_name() and expand_ambiguous() align names to
Perch's binomial labels. Network and subprocess calls go through the get_json and run
parameters.
"""
from __future__ import annotations

import subprocess
import sys
import tempfile
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import netfetch
from user_agent import UA

INAT = "https://api.inaturalist.org/v1"
ALA_BIOCACHE = "https://biocache-ws.ala.org.au/ws"

# Default taxa, each both an iNaturalist iconic taxon and an ALA class name.
DEFAULT_TAXA = ("Aves", "Amphibia", "Mammalia", "Reptilia")

# iNaturalist taxon ranks accepted as species level. normalise_name cuts the lower ranks
# to the binomial.
_SPECIES_RANKS = {"species", "subspecies", "variety", "form"}


def _default_get_json(url: str):
    """JSON GET through netfetch with the project User-Agent."""
    return netfetch.get_json(url, headers=UA)


# ---------------------------------------------------------------------------
# Name normalisation / alignment
# ---------------------------------------------------------------------------
def normalise_name(name: str) -> str | None:
    """The binomial (first two words) of a scientific name, or None for a genus alone or an
    open-nomenclature name (sp., cf., aff.). A non-breaking space counts as a space."""
    if not name:
        return None
    toks = name.replace(" ", " ").split()
    if len(toks) < 2:
        return None                      # genus only
    if toks[1].rstrip(".").lower() in {"sp", "spp", "cf", "aff"}:
        return None                      # open nomenclature
    return f"{toks[0]} {toks[1]}"


def expand_ambiguous(scientific_name: str) -> list[str]:
    """Every binomial in a label that joins alternatives with " or ". A bare second epithet
    takes the genus before it, and a part naming no species is dropped."""
    out: list[str] = []
    last_genus: str | None = None
    for part in scientific_name.split(" or "):
        toks = part.split()
        if len(toks) == 1 and last_genus and toks[0][:1].islower():
            part = f"{last_genus} {toks[0]}"
        binom = normalise_name(part)
        if binom:
            out.append(binom)
            last_genus = binom.split()[0]
        elif toks:
            last_genus = toks[0]         # an unresolved part still supplies the genus
    # de-dup, preserve order
    seen: set[str] = set()
    return [n for n in out if not (n in seen or seen.add(n))]


# ---------------------------------------------------------------------------
# Occurrence sources
# ---------------------------------------------------------------------------
def source_ala(lat: float, lon: float, radius_km: float, *, taxa=DEFAULT_TAXA,
               region: str | None = None, min_count: int = 1,
               flimit: int = 5000, get_json=_default_get_json) -> set[str]:
    """Binomials with at least *min_count* Atlas of Living Australia records within
    *radius_km* of the point. With *region* (an IBRA7 subregion name, ALA layer cl1049) the
    whole region is queried instead. At most *flimit* species come back."""
    params = [("q", "*:*"), ("pageSize", "0"), ("facets", "species"),
              ("flimit", str(flimit))]
    if taxa:
        params.append(("fq", " OR ".join(f"class:{t}" for t in taxa)))
    if region:
        params.append(("fq", f'cl1049:"{region}"'))
    else:
        params += [("lat", str(lat)), ("lon", str(lon)), ("radius", str(radius_km))]
    url = f"{ALA_BIOCACHE}/occurrences/search?" + urllib.parse.urlencode(params)
    data = get_json(url)
    names: set[str] = set()
    for facet in data.get("facetResults", []):
        if facet.get("fieldName") != "species":
            continue
        for r in facet.get("fieldResult", []):
            if r.get("count", 0) < min_count:
                continue
            binom = normalise_name(r.get("label", ""))
            if binom:
                names.add(binom)
    return names


def source_inat(lat: float, lon: float, radius_km: float, *, iconic_taxa=DEFAULT_TAXA,
                min_count: int = 1, per_page: int = 500, max_pages: int = 40,
                get_json=_default_get_json) -> set[str]:
    """Binomials with at least *min_count* research-grade iNaturalist observations within
    *radius_km* of the point."""
    names: set[str] = set()
    for page in range(1, max_pages + 1):
        params = [("lat", str(lat)), ("lng", str(lon)), ("radius", str(radius_km)),
                  ("quality_grade", "research"), ("per_page", str(per_page)),
                  ("page", str(page))]
        params += [("iconic_taxa[]", t) for t in (iconic_taxa or ())]
        url = f"{INAT}/observations/species_counts?" + urllib.parse.urlencode(params)
        data = get_json(url)
        results = data.get("results", [])
        if not results:
            break
        for r in results:
            if r.get("count", 0) < min_count:
                continue
            taxon = r.get("taxon") or {}
            if taxon.get("rank") and taxon["rank"] not in _SPECIES_RANKS:
                continue
            binom = normalise_name(taxon.get("name", ""))
            if binom:
                names.add(binom)
        total = data.get("total_results", 0)
        if page * per_page >= total:
            break
    return names


# ---------------------------------------------------------------------------
# Range / curated sources
# ---------------------------------------------------------------------------
def source_birdnet(lat: float, lon: float, *, sf_thresh: float = 0.01,
                   run=subprocess.run) -> set[str]:
    """Year-round BirdNET range list at a location, at *sf_thresh*: the model the birds
    profile's range filter uses."""
    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / "species.txt"
        cmd = [sys.executable, "-m", "birdnet_analyzer.species", str(out),
               "--lat", str(lat), "--lon", str(lon), "--week", "-1",
               "--sf_thresh", str(sf_thresh), "--sortby", "alpha"]
        run(cmd, check=True, capture_output=True)
        names: set[str] = set()
        for line in out.read_text().splitlines():
            line = line.strip()
            if "_" in line:
                names.add(line.split("_", 1)[0])   # lines are <scientific>_<common name>
        return names


def _find_vicfrognet_labels() -> Path | None:
    """The first VicFrogNET labels file under models/vicfrognet, at any depth."""
    d = Path(__file__).resolve().parent.parent / "models" / "vicfrognet"
    hits = sorted(d.glob("**/*Labels*.txt"))
    return hits[0] if hits else None


def source_vicfrognet(*, labels_path: Path | None = None) -> set[str]:
    """The VicFrogNET frog species as binomials, each " or " label expanded. Empty
    when there is no labels file."""
    path = Path(labels_path) if labels_path else _find_vicfrognet_labels()
    if not path or not path.exists():
        return set()
    names: set[str] = set()
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line:
            continue
        scientific = line.split("_", 1)[0]   # lines are <scientific>_<common name>
        names.update(expand_ambiguous(scientific))
    return names


def source_curated(path: Path) -> set[str]:
    """Names from a curated file, one per line with `#` comments, taken as written. Empty
    when the file is absent."""
    path = Path(path)
    if not path.exists():
        return set()
    names: set[str] = set()
    for line in path.read_text().splitlines():
        line = line.split("#", 1)[0].strip()
        if line:
            names.add(line)
    return names
