"""HTTP helpers shared by the scripts that fetch from web APIs.

get_json() retries HTTP 429 and transient network errors.
download_file() streams a size-capped body and refuses error-page content types.
Every file write is staged as `<name>.part` and moved into place with os.replace().

Also holds redact_key() for request URLs kept in raw records.
"""
from __future__ import annotations

import json
import os
import re
import socket
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

# Adds scripts/ to sys.path for the fsutil import when this module is loaded by file
# location.
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import fsutil

# Network errors get_json() retries. HTTPError is a subclass of URLError, so its except
# clause must come first to keep 4xx responses out of this tuple.
_TRANSIENT = (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError)

# Content-Type prefixes download_file() treats as an error page.
_ERROR_CONTENT_TYPES = ("text/", "application/json", "application/xml",
                        "application/xhtml")


class DownloadError(Exception):
        """A download refused for its size or its Content-Type."""


def get_json(url: str, *, headers: dict, retries: int = 4, timeout: int = 30):
    """GET *url* and parse the JSON.
    Retries HTTP 429 and transient network errors with backoff."""
    req = urllib.request.Request(url, headers=headers)
    last_exc: Exception | None = None
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < retries - 1:
                last_exc = e
                time.sleep(2 ** attempt * 2)
                continue
            raise
        except _TRANSIENT as e:
            if attempt < retries - 1:
                last_exc = e
                time.sleep(2 ** attempt * 2)
                continue
            raise
    # Reached only when retries < 1. Any real attempt returns or raises inside the loop.
    raise last_exc if last_exc else RuntimeError(f"get_json exhausted retries: {url}")


def download_file(url: str, dest, *, headers: dict, max_mb: float = 50,
                  allow_prefixes: tuple[str, ...] | None = None,
                  timeout: int = 60) -> None:
    """Stream *url* to *dest*, refusing a body over *max_mb* or an unacceptable Content-Type:
    one outside *allow_prefixes* when given, else one in _ERROR_CONTENT_TYPES. A failed
    transfer leaves *dest* as it was."""
    dest = Path(dest)
    max_bytes = int(max_mb * 1024 * 1024)
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        ctype = (r.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if allow_prefixes is not None:
            if not any(ctype.startswith(p) for p in allow_prefixes):
                raise DownloadError(
                    f"{url}: content-type {ctype!r} not in {allow_prefixes}")
        elif ctype and any(ctype.startswith(p) for p in _ERROR_CONTENT_TYPES):
            raise DownloadError(f"{url}: refusing error-page content-type {ctype!r}")

        clen = r.headers.get("Content-Length")
        if clen and clen.isdigit() and int(clen) > max_bytes:
            raise DownloadError(f"{url}: {clen} bytes exceeds cap {max_bytes}")

        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(dest.name + ".part")
        tmp.unlink(missing_ok=True)
        n = 0
        try:
            with tmp.open("wb") as f:
                while True:
                    chunk = r.read(65536)
                    if not chunk:
                        break
                    n += len(chunk)
                    if n > max_bytes:
                        raise DownloadError(
                            f"{url}: stream exceeded cap {max_bytes} bytes")
                    f.write(chunk)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
    os.replace(tmp, dest)


def redact_key(url: str) -> str:
    """*url* with the value of any `key` query parameter replaced by <redacted>."""
    # A regex keeps the rest of the query as sent. Parsing and re-encoding the query
    # would normalise its escapes.
    return re.sub(r"(?<=[?&])key=[^&]*", "key=<redacted>", url)


def write_raw_json(path, payload: dict) -> None:
    """Write a raw API response body to *path* as JSON, atomically."""
    fsutil.atomic_write_json(path, payload)
