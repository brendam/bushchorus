"""
identity.py — who is reviewing, resolved once per request.

When settings.ACCESS_TEAM and settings.ACCESS_AUD are set, a Cloudflare Access token
(the Cf-Access-Jwt-Assertion header) is verified against the team's signing keys and
its email is mapped to a reviewer row. Otherwise the request is the deployment's own
reviewer (settings.REVIEWER_ID). A write may name a reviewer_id in its body
(writer_id()), and a verified identity overrides it. The app's middleware places the
result on reviews.CURRENT_REVIEWER.
"""
from __future__ import annotations

import json
import logging
import threading
import time
import urllib.request
from collections.abc import Mapping
from dataclasses import dataclass, field

import jwt

from . import reviews, settings

log = logging.getLogger(__name__)

HEADER = "Cf-Access-Jwt-Assertion"
_JWKS_TTL_S = 3600.0        # steady-state refresh of the team's signing keys
_MISS_REFETCH_S = 60.0      # an unknown `kid` (key rotation) refetches at most this often
_FETCH_RETRY_S = 10.0       # a failed JWKS fetch is retried at most this often


class IdentityError(Exception):
    """A request identity that cannot be accepted, with the HTTP status in `status`."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


# --- Signing keys -------------------------------------------------------------------

def _fetch_jwks(team: str) -> dict:
    """The team's published JWKS."""
    url = f"https://{team}.cloudflareaccess.com/cdn-cgi/access/certs"
    with urllib.request.urlopen(url, timeout=10) as r:
        return json.load(r)


@dataclass
class _Keys:
    fetched_at: float
    keys: dict[str, jwt.PyJWK] = field(default_factory=dict)   # kid -> public key
    miss_refetch_at: float = float("-inf")


_cache: dict[str, _Keys] = {}
_fetch_failed: dict[str, tuple[float, str]] = {}   # team -> (failure time, 503 message)
_lock = threading.Lock()


def reset_key_cache() -> None:
    with _lock:
        _cache.clear()
        _fetch_failed.clear()


def _load_keys(team: str, now: float) -> _Keys:
    failed = _fetch_failed.get(team)
    if failed and now - failed[0] < _FETCH_RETRY_S:
        raise IdentityError(503, failed[1])
    try:
        jwks = _fetch_jwks(team)
    except Exception as e:   # network, HTTP, JSON — all "cannot verify right now"
        message = f"cannot fetch the Access signing keys: {e}"
        _fetch_failed[team] = (now, message)
        raise IdentityError(503, message) from e
    _fetch_failed.pop(team, None)
    keys: dict[str, jwt.PyJWK] = {}
    for k in jwks.get("keys", []):
        kid = k.get("kid")
        if kid:
            keys[kid] = jwt.PyJWK(k, algorithm="RS256")
    return _Keys(fetched_at=now, keys=keys)


def _signing_key(team: str, kid: str | None) -> jwt.PyJWK | None:
    now = time.monotonic()
    with _lock:
        entry = _cache.get(team)
        if entry is None or now - entry.fetched_at > _JWKS_TTL_S:
            entry = _cache[team] = _load_keys(team, now)
        if kid not in entry.keys and now - entry.miss_refetch_at > _MISS_REFETCH_S:
            entry = _cache[team] = _load_keys(team, now)
            entry.miss_refetch_at = now
        return entry.keys.get(kid) if kid else None


# --- Verification ---------------------------------------------------------------------

def verify(token: str) -> dict:
    """The claims of an Access token signed by the team's key for settings.ACCESS_AUD, else
    IdentityError(401). IdentityError(503) when the signing keys cannot be fetched."""
    team, aud = settings.ACCESS_TEAM, settings.ACCESS_AUD
    try:
        kid = jwt.get_unverified_header(token).get("kid")
    except jwt.PyJWTError as e:
        raise IdentityError(401, f"invalid Access token: {e}") from e
    key = _signing_key(team, kid)
    if key is None:
        raise IdentityError(401, "Access token signed by an unknown key")
    try:
        return jwt.decode(token, key, algorithms=["RS256"], audience=aud,
                          issuer=f"https://{team}.cloudflareaccess.com",
                          options={"require": ["exp", "iat"]})
    except jwt.PyJWTError as e:
        raise IdentityError(401, f"invalid Access token: {e}") from e


def resolve(headers: Mapping[str, str]) -> reviews.Reviewer:
    """The identity for a request: the verified Access login, or the deployment's
    own reviewer."""
    default = reviews.Reviewer(settings.REVIEWER_ID, settings.REVIEWER)
    if not (settings.ACCESS_TEAM and settings.ACCESS_AUD):
        return default
    token = headers.get(HEADER) or headers.get(HEADER.lower())
    if not token:
        return default            # no Access header — a client reaching the app directly
    claims = verify(token)
    email = (claims.get("email") or "").strip()
    if not email:
        raise IdentityError(401, "Access token carries no email claim")
    row = reviews.reviewer_by_email(email)
    if row is None:
        raise IdentityError(
            403, f"{email} is signed in but is not a registered reviewer — add them to "
                 f"BUSHCHORUS_REVIEWERS (slug:Display Name:email) and redeploy")
    return reviews.Reviewer(row["reviewer_id"], row["display_name"] or row["reviewer_id"],
                            verified=True)


def is_owner() -> bool:
    """Whether the request's reviewer is the deployment's own (settings.REVIEWER_ID)."""
    return reviews.current_reviewer().reviewer_id == settings.REVIEWER_ID


def writer_id(body_reviewer_id: str | None) -> str:
    """The reviewer id a write is recorded under. A verified request ignores
    *body_reviewer_id*."""
    who = reviews.current_reviewer()
    if who.verified or not body_reviewer_id:
        return who.reviewer_id
    if body_reviewer_id != settings.REVIEWER_ID and all(
            body_reviewer_id != rid for rid, _display, _email in settings.REVIEWERS):
        raise IdentityError(
            400, f"reviewer_id {body_reviewer_id!r} is not the app's own reviewer "
                 f"or one in BUSHCHORUS_REVIEWERS")
    return body_reviewer_id


# --- Startup --------------------------------------------------------------------------

def check_configured_reviewer() -> None:
    """Log the deployment's reviewer identity at startup, and warn when it has no
    verdicts in a store that holds some."""
    ids = reviews.reviewer_ids_with_verdicts()
    access = "on" if settings.ACCESS_TEAM and settings.ACCESS_AUD else "off"
    log.info("reviewer identity: %s (%s); Access verification %s",
             settings.REVIEWER_ID, settings.REVIEWER, access)
    if ids and settings.REVIEWER_ID not in ids:
        log.warning(
            "BUSHCHORUS_REVIEWER_ID=%r has no verdicts in this store; the verdicts so far "
            "are by %s. LAN verdicts will now be recorded under a NEW reviewer — if that "
            "is not intended, set BUSHCHORUS_REVIEWER_ID to the existing one.",
            settings.REVIEWER_ID, ", ".join(sorted(ids)))
