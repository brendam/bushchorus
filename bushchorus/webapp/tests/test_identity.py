"""Tests for reviewer identity (environment, request body, Access) and owner-only routes."""
from __future__ import annotations

import inspect
import logging
import re
import sqlite3
import subprocess
import time
from pathlib import Path

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm

from webapp import identity, reviews, settings
from webapp.tests._helpers import LOC_1, ClipKey

BIRDNET = Path(__file__).resolve().parents[2]
REPO = BIRDNET.parent

CLIP = ClipKey(profile="birds", deployment_id=LOC_1,
               file="f1.WAV", start_s=39.0, scientific_name="Acanthiza reguloides")

TEAM = "testteam"
AUD = "0123456789abcdef"
KID = "test-key-1"


# --- Test signing keys and tokens -------------------------------------------------

def _keypair():
    priv = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = priv.private_bytes(serialization.Encoding.PEM,
                             serialization.PrivateFormat.PKCS8,
                             serialization.NoEncryption())
    jwk = RSAAlgorithm.to_jwk(priv.public_key(), as_dict=True)
    jwk.update(kid=KID, alg="RS256", use="sig")
    return pem, jwk


_PRIV_PEM, _JWK = _keypair()
_OTHER_PEM, _ = _keypair()


def _token(email: str, *, pem: bytes = _PRIV_PEM, aud: str = AUD,
           team: str = TEAM, exp_in: int = 300) -> str:
    now = int(time.time())
    claims = {"email": email, "aud": [aud], "iss": f"https://{team}.cloudflareaccess.com",
              "iat": now, "exp": now + exp_in, "sub": "test-subject"}
    return jwt.encode(claims, pem, algorithm="RS256", headers={"kid": KID})


@pytest.fixture
def access(monkeypatch):
    """Turn Access verification on, against the module's test keys with no network fetch."""
    monkeypatch.setattr(settings, "ACCESS_TEAM", TEAM)
    monkeypatch.setattr(settings, "ACCESS_AUD", AUD)
    monkeypatch.setattr(identity, "_fetch_jwks", lambda team: {"keys": [_JWK]})
    identity.reset_key_cache()
    yield
    identity.reset_key_cache()


def _reviewer_ids(review_dir) -> set[str]:
    con = sqlite3.connect(review_dir / "reviews.sqlite")
    try:
        return {r[0] for r in con.execute("SELECT reviewer_id FROM review")}
    finally:
        con.close()


def _reviewer_row(review_dir, rid: str):
    con = sqlite3.connect(review_dir / "reviews.sqlite")
    try:
        return con.execute("SELECT display_name, email, inat_username FROM reviewer "
                           "WHERE reviewer_id=?", (rid,)).fetchone()
    finally:
        con.close()


# --- Reviewer configuration -------------------------------------------------------

def test_default_identity_is_a_neutral_placeholder():
    """An empty environment gives the placeholder reviewer. A set email is stored lowercased."""
    rid, display, email = settings.reviewer_from_env({})
    assert rid == "reviewer" and display == "Reviewer" and email == ""
    assert settings.reviewer_from_env(
        {"BUSHCHORUS_REVIEWER_ID": "alex", "BUSHCHORUS_REVIEWER": "Alex Ng",
         "BUSHCHORUS_REVIEWER_EMAIL": "Alex@Example.com"}) == \
        ("alex", "Alex Ng", "alex@example.com")


_EMAIL_DOMAIN = re.compile(r"(?<=[\w\"'])@(?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,}\b")


def test_no_email_address_in_app_source():
    for mod in (settings, reviews, identity):
        found = set(_EMAIL_DOMAIN.findall(inspect.getsource(mod)))
        assert found <= {"@example.com"}, (mod.__name__, found)


def _private_strings() -> list[str]:
    """Private strings from private-strings.local.txt under the local/ root."""
    path = settings.config.PRIVATE_STRINGS
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    return sorted({w.strip() for w in lines if w.strip() and not w.lstrip().startswith("#")})


def _shipped_files() -> list[str]:
    """Tracked files that `git archive` ships, as paths relative to the repository root.
    `git check-attr` on a file does not report a folder's rule, so each parent folder is checked."""
    try:
        files = [f for f in subprocess.run(["git", "ls-files", "-z"], cwd=REPO, check=True,
                                           capture_output=True).stdout.decode().split("\0") if f]
        folders = sorted({str(Path(f).parents[i]) for f in files
                          for i in range(len(Path(f).parents) - 1)})
        attrs = subprocess.run(["git", "check-attr", "-z", "--stdin", "export-ignore"],
                               cwd=REPO, check=True, capture_output=True,
                               input="\0".join(files + folders).encode()).stdout.decode()
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("not a git checkout")
    parts = attrs.split("\0")
    ignored = {parts[i] for i in range(0, len(parts) - 2, 3) if parts[i + 2] == "set"}
    return [f for f in files
            if f not in ignored and not any(str(d) in ignored for d in Path(f).parents)]


def test_a_file_under_an_export_ignored_folder_is_not_shipped():
    shipped = _shipped_files()
    assert "bushchorus/config.py" in shipped
    assert not [f for f in shipped if f.startswith("bushchorus/reports/")]


def test_no_private_string_in_the_shipped_tree():
    """No word in private-strings.local.txt appears in any shipped file.
    LICENSE is skipped: its copyright line names the owner on purpose."""
    needles = _private_strings()
    if not needles:
        pytest.skip("no private-strings.local.txt")
    hits = []
    for name in _shipped_files():
        path = REPO / name
        if name == "LICENSE" or not path.is_file():
            continue
        text = path.read_bytes().decode("utf-8", "ignore")
        hits += [(name, n) for n in needles
                 if re.search(rf"(?<![\w]){re.escape(n)}(?![\w])", text, re.IGNORECASE)]
    assert not hits, hits


def test_extra_reviewers_env_parses_slug_display_email():
    assert settings.parse_reviewers("sam:Sam:sam@example.com; ana:Ana Ng:Ana@Example.org") \
        == [("sam", "Sam", "sam@example.com"), ("ana", "Ana Ng", "ana@example.org")]
    assert settings.parse_reviewers("") == []
    assert settings.parse_reviewers("sam") == [("sam", "sam", "")]
    with pytest.raises(ValueError):
        settings.parse_reviewers("Not A Slug:Whatever")


def test_fresh_store_seeds_the_configured_reviewer(review_dir, monkeypatch):
    monkeypatch.setattr(settings, "REVIEWER_ID", "alex")
    monkeypatch.setattr(settings, "REVIEWER", "Alex Ng")
    monkeypatch.setattr(settings, "REVIEWER_EMAIL", "alex@example.com")
    monkeypatch.setattr(settings, "REVIEWERS", [("sam", "Sam", "sam@example.com")])
    reviews.init_db()
    assert _reviewer_row(review_dir, "alex") == ("Alex Ng", "alex@example.com", None)
    assert _reviewer_row(review_dir, "sam") == ("Sam", "sam@example.com", None)
    # a verdict saved with no reviewer_id is recorded under REVIEWER_ID
    reviews.set_verdict(**CLIP, common_name="x", confidence=0.5, verdict="accept")
    assert _reviewer_ids(review_dir) == {"alex"}
    assert reviews.get_history(**CLIP)[0]["reviewer"] == "Alex Ng"


def test_reseeding_never_blanks_an_existing_email_or_username(review_dir, monkeypatch):
    """A re-seed updates the display name. reviewer_by_email() ignores case."""
    reviews.init_db()
    reviews.ensure_reviewer("alex", "Alex", email="alex@example.com", inat_username="alexng")
    reviews.ensure_reviewer("alex", "Alex N.", email="")
    assert _reviewer_row(review_dir, "alex") == ("Alex N.", "alex@example.com", "alexng")
    found = reviews.reviewer_by_email("ALEX@example.com")
    assert found is not None and found["reviewer_id"] == "alex"
    assert reviews.reviewer_by_email("nobody@example.com") is None


def test_startup_warns_when_the_configured_reviewer_has_no_verdicts(
        review_dir, monkeypatch, caplog):
    """The warning names the reviewers that hold verdicts. Nothing is logged once the
    configured reviewer holds some."""
    monkeypatch.setattr(settings, "REVIEWER_ID", "alex")
    reviews.init_db()
    reviews.set_verdict(**CLIP, common_name="x", confidence=0.5, verdict="accept")
    monkeypatch.setattr(settings, "REVIEWER_ID", "reviewer")
    with caplog.at_level(logging.WARNING, logger="webapp.identity"):
        identity.check_configured_reviewer()
    assert any("reviewer" in r.message and "alex" in r.message for r in caplog.records)
    caplog.clear()
    monkeypatch.setattr(settings, "REVIEWER_ID", "alex")
    with caplog.at_level(logging.WARNING, logger="webapp.identity"):
        identity.check_configured_reviewer()
    assert not caplog.records


# --- Requests without Cloudflare Access -------------------------------------------

def _verdict_body(**over) -> dict:
    return {**CLIP, "common_name": "Buff-rumped Thornbill", "confidence": 0.95,
            "verdict": "accept", **over}


def test_lan_verdict_lands_under_the_env_reviewer(client, review_dir):
    r = client.post("/api/verdict", json=_verdict_body())
    assert r.status_code == 200 and r.json()["verdict"] == "accept"
    assert _reviewer_ids(review_dir) == {settings.REVIEWER_ID}


def test_lan_body_reviewer_id_is_honoured_for_a_registered_reviewer(
        client, review_dir, monkeypatch):
    monkeypatch.setattr(settings, "REVIEWERS", [("script-bot", "Script", "")])
    r = client.post("/api/verdict", json=_verdict_body(reviewer_id="script-bot"))
    assert r.status_code == 200
    assert _reviewer_ids(review_dir) == {"script-bot"}


def test_lan_body_reviewer_id_may_name_the_owner(client, review_dir):
    r = client.post("/api/verdict", json=_verdict_body(reviewer_id=settings.REVIEWER_ID))
    assert r.status_code == 200
    assert _reviewer_ids(review_dir) == {settings.REVIEWER_ID}


def test_lan_body_reviewer_id_not_registered_is_refused(client, review_dir):
    r = client.post("/api/verdict", json=_verdict_body(reviewer_id="script-bto"))
    assert r.status_code == 400
    assert "script-bto" in r.json()["error"]
    assert _reviewer_ids(review_dir) == set()


def test_access_header_is_ignored_when_access_is_not_configured(client, review_dir):
    assert not settings.ACCESS_TEAM
    r = client.post("/api/verdict", json=_verdict_body(),
                    headers={"Cf-Access-Jwt-Assertion": _token("sam@example.com")})
    assert r.status_code == 200
    assert _reviewer_ids(review_dir) == {settings.REVIEWER_ID}


def test_footer_names_the_reviewer(client):
    html = client.get("/?cls=bird&scope=all").text
    assert f"reviewing as {settings.REVIEWER}" in html


# --- Requests: through Cloudflare Access ------------------------------------------

@pytest.fixture
def sam(client):
    """A helper reviewer `sam`, and the Access header for a valid token with their email."""
    reviews.ensure_reviewer("sam", "Sam", email="sam@example.com")
    return {"Cf-Access-Jwt-Assertion": _token("sam@example.com")}


def test_access_identity_overrides_the_body_and_the_env(client, review_dir, access, sam):
    r = client.post("/api/verdict", json=_verdict_body(reviewer_id="intruder"),
                    headers=sam)
    assert r.status_code == 200, r.text
    assert _reviewer_ids(review_dir) == {"sam"}
    # the response reads the clip as sam, and the env reviewer's row stays not-reviewed
    assert r.json()["verdict"] == "accept"
    assert reviews.get_review(**CLIP)["verdict"] == "not-reviewed"
    assert reviews.get_history(**CLIP)[0]["reviewer"] == "Sam"


def test_access_identity_reaches_the_pages(client, review_dir, access, sam):
    html = client.get("/?cls=bird&scope=all", headers=sam).text
    assert "reviewing as Sam" in html


def test_access_unknown_email_is_refused(client, review_dir, access):
    r = client.post("/api/verdict", json=_verdict_body(),
                    headers={"Cf-Access-Jwt-Assertion": _token("stranger@example.com")})
    assert r.status_code == 403
    assert "stranger@example.com" in r.json()["error"]
    assert not (review_dir / "reviews.sqlite").exists() or _reviewer_ids(review_dir) == set()


@pytest.mark.parametrize("bad", [
    pytest.param(lambda: _token("sam@example.com", pem=_OTHER_PEM), id="forged-signature"),
    pytest.param(lambda: _token("sam@example.com", aud="another-app"), id="wrong-audience"),
    pytest.param(lambda: _token("sam@example.com", team="otherteam"), id="wrong-issuer"),
    pytest.param(lambda: _token("sam@example.com", exp_in=-60), id="expired"),
    pytest.param(lambda: "not.a.jwt", id="garbage"),
])
def test_access_bad_token_is_401_even_for_a_known_email(client, review_dir, access, sam, bad):
    r = client.post("/api/verdict", json=_verdict_body(),
                    headers={"Cf-Access-Jwt-Assertion": bad()})
    assert r.status_code == 401, r.text
    assert _reviewer_ids(review_dir) == set()


def test_access_configured_but_no_header_falls_back_to_the_lan_identity(
        client, review_dir, access):
    r = client.post("/api/verdict", json=_verdict_body())
    assert r.status_code == 200
    assert _reviewer_ids(review_dir) == {settings.REVIEWER_ID}


def test_access_keys_are_refetched_once_for_an_unknown_kid(client, access, sam, monkeypatch):
    calls = []
    empty_then_real = iter([{"keys": []}, {"keys": [_JWK]}])
    monkeypatch.setattr(identity, "_fetch_jwks",
                        lambda team: (calls.append(team), next(empty_then_real))[1])
    identity.reset_key_cache()
    r = client.post("/api/verdict", json=_verdict_body(), headers=sam)
    assert r.status_code == 200, r.text
    assert calls == [TEAM, TEAM]


def test_a_failed_key_fetch_is_not_retried_on_the_next_request(client, access, sam,
                                                                monkeypatch):
    calls = []

    def unreachable(team):
        calls.append(team)
        raise OSError("unreachable")

    clock = [1000.0]
    monkeypatch.setattr(identity, "_fetch_jwks", unreachable)
    monkeypatch.setattr(identity.time, "monotonic", lambda: clock[0])
    identity.reset_key_cache()
    for _ in range(3):
        assert client.get("/healthz", headers=sam).status_code == 503
    assert calls == [TEAM]
    clock[0] += identity._FETCH_RETRY_S + 1
    assert client.get("/healthz", headers=sam).status_code == 503
    assert calls == [TEAM, TEAM]


# --- Owner-only routes ------------------------------------------------------------
# The owner is the BUSHCHORUS_REVIEWER_ID slug, on the LAN or signed in through Access.

OWNER_EMAIL = "owner@example.com"
SIGNOFF = {"dep_id": LOC_1, "signed_off": "1", "cls": "bird"}


@pytest.fixture
def owner(client, monkeypatch):
    """The Access header for the deployment's own reviewer, registered under OWNER_EMAIL."""
    monkeypatch.setattr(settings, "REVIEWER_EMAIL", OWNER_EMAIL)
    reviews.ensure_reviewer(settings.REVIEWER_ID, settings.REVIEWER, email=OWNER_EMAIL)
    return {"Cf-Access-Jwt-Assertion": _token(OWNER_EMAIL)}


@pytest.fixture
def backup_dir(tmp_path, monkeypatch):
    d = tmp_path / "backups"
    monkeypatch.setattr(settings, "BACKUP_DIR", d)
    return d


def test_lan_browser_is_the_owner_and_sees_the_storage_page(client):
    html = client.get("/?cls=bird&scope=all").text
    assert 'href="/deployments' in html
    assert client.get("/deployments?cls=bird").status_code == 200


def test_helper_never_sees_the_storage_page(client, review_dir, access, sam, backup_dir):
    html = client.get("/?cls=bird&scope=all", headers=sam).text
    assert "reviewing as Sam" in html
    assert 'href="/deployments' not in html
    r = client.get("/deployments?cls=bird", headers=sam)
    assert r.status_code == 403, r.text
    r = client.post("/deployments/signoff", headers=sam, data=SIGNOFF, follow_redirects=False)
    assert r.status_code == 403 and reviews.get_signoffs() == {}
    assert client.get("/api/storage/signed-off", headers=sam).status_code == 403
    assert client.post("/api/backup", headers=sam).status_code == 403
    assert not backup_dir.exists() or not list(backup_dir.iterdir())


def test_owner_signed_in_through_access_keeps_the_storage_page(client, review_dir, access,
                                                                 owner, backup_dir):
    html = client.get("/?cls=bird&scope=all", headers=owner).text
    assert f"reviewing as {settings.REVIEWER} (signed in)" in html
    assert 'href="/deployments' in html
    assert client.get("/deployments?cls=bird", headers=owner).status_code == 200
    r = client.post("/deployments/signoff", headers=owner, data=SIGNOFF, follow_redirects=False)
    assert r.status_code == 303
    assert reviews.get_signoffs()[LOC_1]["reviewer"] == settings.REVIEWER
    assert client.get("/api/storage/signed-off", headers=owner).status_code == 200
    r = client.post("/api/backup", headers=owner)
    assert r.status_code == 200 and r.json()["ok"], r.text


def test_reviewer_columns_default_to_empty():
    defaults = re.findall(r"reviewer\w*\s+TEXT[^,\n]*DEFAULT\s+'([^']*)'",
                          inspect.getsource(reviews), re.IGNORECASE)
    assert defaults and set(defaults) == {""}, defaults
