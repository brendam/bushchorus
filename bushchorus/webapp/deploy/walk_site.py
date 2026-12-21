#!/usr/bin/env python
"""Link checker for a running review app at BASE_URL.

Crawls the index, deployments and species pages of every class the app offers. Fetches every
photo, audio, static and API asset the species pages link to, and checks each external link.

Usage: python webapp/deploy/walk_site.py BASE_URL
"""
import sys
import time
import urllib.error
import urllib.request
from html.parser import HTMLParser
from urllib.parse import parse_qs, urldefrag, urljoin, urlsplit

BASE = ""
UA = "Mozilla/5.0 (link-checker; bushchorus site walk)"

internal_pages = []      # (url, status, error)
internal_assets = {}     # (status, error) by url
external_links = {}       # (status, error) by url
link_sources = {}        # the species pages that link to each url


class LinkExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []   # (tag, url)
        self.classes = []
        self._in_cls_select = False
    def handle_starttag(self, tag, attrs):
        d = dict(attrs)
        if tag == "select":
            self._in_cls_select = d.get("name") == "cls"
        elif tag == "option" and self._in_cls_select and d.get("value"):
            self.classes.append(d["value"])
        # A copy-link href starts with BUSHCHORUS_PUBLIC_URL when that is set, and
        # check_external() would request every clip's link from that host.
        if "copy-link" in (d.get("class") or "").split():
            return
        for attr in ("href", "src"):
            if attr in d and d[attr]:
                self.links.append((tag, d[attr]))
    def handle_endtag(self, tag):
        if tag == "select":
            self._in_cls_select = False


def extract(body):
    """The LinkExtractor for a fetched page body."""
    ex = LinkExtractor()
    ex.feed(body.decode("utf-8", "replace"))
    return ex


def fetch(url, method="GET", timeout=30):
    req = urllib.request.Request(url, method=method, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read() if method == "GET" else b""
            return r.status, r.headers.get_content_type(), body, None
    except urllib.error.HTTPError as e:
        return e.code, None, b"", None
    except Exception as e:
        return None, None, b"", f"{type(e).__name__}: {e}"


def check_external(url):
    if url in external_links:
        return
    # Try HEAD, fall back to GET (many servers reject HEAD).
    status, _, _, err = fetch(url, method="HEAD", timeout=25)
    if err or (status and status >= 400):
        status, _, _, err = fetch(url, method="GET", timeout=25)
    external_links[url] = (status, err)
    time.sleep(0.3)


def is_internal(url):
    return url.startswith(BASE) or url.startswith("/")


def walk():
    status, ctype, body, err = fetch(f"{BASE}/")
    internal_pages.append((f"{BASE}/", status, err or ""))
    classes = extract(body).classes if body else []

    species = {}             # the first href to each species page, by (cls, path)
    for cls in classes:
        page = f"{BASE}/?cls={cls}"
        status, ctype, body, err = fetch(page)
        internal_pages.append((page, status, err or ""))
        for _tag, href in (extract(body).links if body else []):
            if href.startswith("/species/"):
                species.setdefault((cls, href.split("?")[0]), href)
            elif href.startswith("/?") and "sort" in parse_qs(urlsplit(href).query):
                sorted_page = urljoin(BASE, href)
                if all(sorted_page != u for u, _s, _e in internal_pages):
                    status, ctype, body2, err = fetch(sorted_page)
                    internal_pages.append((sorted_page, status, err or ""))

        dep = f"{BASE}/deployments?cls={cls}"
        status, ctype, body, err = fetch(dep)
        internal_pages.append((dep, status, err or ""))

        api = f"{BASE}/api/charts/index?cls={cls}"
        status, ctype, body, err = fetch(api)
        internal_assets[api] = (status, err or "")

    # Every species page found above, then the assets and external links on it.
    for (cls, path), href in sorted(species.items()):
        page = urljoin(BASE, href)
        status, ctype, body, err = fetch(page)
        internal_pages.append((page, status, err or ""))
        if not body:
            continue
        for _tag, href in extract(body).links:
            if href.startswith("data:") or href.startswith("#"):
                continue
            full = urljoin(BASE, urldefrag(href)[0])
            link_sources.setdefault(full, set()).add(page)
            if is_internal(full):
                # Photo, audio, static and API links are fetched. Other internal links are not.
                p = full.split(BASE)[-1]
                if (p.startswith("/photo/") or p.startswith("/audio/")
                        or p.startswith("/static/") or p.startswith("/api/")):
                    if full not in internal_assets:
                        st, ct, bd, er = fetch(full)
                        internal_assets[full] = (st, er or "")
            else:
                check_external(full)
        # The species chart data. The page fetches it from script, so it has no link.
        sp = path.split("/species/")[-1]
        capi = f"{BASE}/api/charts/species/{sp}?cls={cls}"
        if capi not in internal_assets:
            st, ct, bd, er = fetch(capi)
            internal_assets[capi] = (st, er or "")


def report():
    def bad(status, err):
        return err or status is None or status >= 400

    print(f"\n{'='*70}\nWALK REPORT — {BASE}\n{'='*70}")
    print(f"\nInternal pages crawled: {len(internal_pages)}")
    page_bad = [(u, s, e) for u, s, e in internal_pages if bad(s, e)]
    print(f"  broken: {len(page_bad)}")
    for u, s, e in page_bad:
        print(f"    [{s}] {u}  {e}")

    print(f"\nInternal assets checked (photo/audio/static/api): {len(internal_assets)}")
    asset_bad = [(u, s, e) for u, (s, e) in internal_assets.items() if bad(s, e)]
    print(f"  broken: {len(asset_bad)}")
    for u, (s, e) in sorted(internal_assets.items()):
        if bad(s, e):
            print(f"    [{s}] {u}  {e}")

    print(f"\nExternal links checked: {len(external_links)}")
    ext_bad = [(u, s, e) for u, (s, e) in external_links.items() if bad(s, e)]
    print(f"  broken/suspect: {len(ext_bad)}")
    for u, (s, e) in sorted(external_links.items()):
        flag = "  <-- CHECK" if bad(s, e) else ""
        print(f"    [{s}] {u}  {e}{flag}")
        if flag:
            for src in sorted(link_sources.get(u, []))[:3]:
                print(f"           on: {src}")

    total_bad = len(page_bad) + len(asset_bad) + len(ext_bad)
    print(f"\n{'='*70}\nTOTAL broken/suspect: {total_bad}\n{'='*70}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: walk_site.py BASE_URL   (e.g. http://<NAS_HOST>:<host port>)")
    BASE = sys.argv[1].rstrip("/")
    t0 = time.time()
    walk()
    report()
    print(f"\nWalked in {time.time()-t0:.0f}s")
