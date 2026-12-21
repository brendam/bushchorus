"""Tests for the web app's container image and its deployment files.

Apart from /healthz, the tests read the build files as text.
"""
from __future__ import annotations

import importlib.metadata as md
from pathlib import Path, PurePosixPath

import pytest
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

import config

BIRDNET_DIR = Path(config.__file__).resolve().parent
WEBAPP = BIRDNET_DIR / "webapp"
DOCKERFILE = WEBAPP / "Dockerfile"
REQUIREMENTS = WEBAPP / "requirements.txt"
LOCK = BIRDNET_DIR / "requirements.lock.txt"

# The packages the web app imports, with the extras the image installs.
# A new runtime import adds its package here.
RUNTIME_ROOTS = ["fastapi", "uvicorn[standard]", "jinja2", "python-multipart",
                 "pydantic", "pandas", "PyJWT[crypto]"]


# --- /healthz ------------------------------------------------------------------

def test_healthz_reports_ok_and_version(client):
    """The endpoint the Dockerfile's HEALTHCHECK polls."""
    r = client.get("/healthz")
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    assert isinstance(body["version"], str) and body["version"]


# --- requirements.txt vs the dev lock ------------------------------------------
# webapp/requirements.txt (the image) must pin the versions requirements.lock.txt (the
# dev environment) pins.

def _parse_pins(path: Path) -> dict[str, str]:
    """The `==` pins in *path*, by canonical package name. Other specifiers are skipped,
    and test_requirements_are_all_pinned catches them."""
    pins = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        req = Requirement(line)
        for spec in req.specifier:
            if spec.operator == "==":
                pins[canonicalize_name(req.name)] = spec.version
    return pins


def _runtime_closure() -> set[str]:
    """Canonical names of RUNTIME_ROOTS and their dependencies, from the installed
    metadata. Markers are evaluated for this interpreter and the extras each parent asks for."""
    seen: set[str] = set()
    # Keyed on (name, extras), so a package reached again with new extras adds their deps.
    visited: set[tuple[str, frozenset]] = set()
    stack = [Requirement(r) for r in RUNTIME_ROOTS]
    while stack:
        req = stack.pop()
        name = canonicalize_name(req.name)
        key = (name, frozenset(req.extras))
        if key in visited:
            continue
        visited.add(key)
        seen.add(name)
        try:
            requires = md.requires(req.name) or []
        except md.PackageNotFoundError:                      # pragma: no cover
            pytest.skip(f"{req.name} is not installed in this env")
        for dep_line in requires:
            dep = Requirement(dep_line)
            if dep.marker is not None:
                # A dependency without an extra marker must hold with extra unset. One with
                # an extra marker must hold for an extra the parent asked for.
                envs = [{"extra": e} for e in req.extras]
                if not (dep.marker.evaluate({"extra": ""})
                        or any(dep.marker.evaluate(e) for e in envs)):
                    continue
            stack.append(dep)
    return seen


def test_requirements_match_the_lock_for_the_whole_runtime_closure():
    lock = _parse_pins(LOCK)
    reqs = _parse_pins(REQUIREMENTS)
    missing, wrong = [], []
    for name in sorted(_runtime_closure()):
        if name not in lock:                                 # pragma: no cover
            pytest.skip(f"{name} is not in requirements.lock.txt — reconcile the lock first")
        if name not in reqs:
            missing.append(f"{name}=={lock[name]}")
        elif reqs[name] != lock[name]:
            wrong.append(f"{name}: requirements.txt {reqs[name]} != lock {lock[name]}")
    assert not missing, "runtime deps absent from webapp/requirements.txt: " + ", ".join(missing)
    assert not wrong, "; ".join(wrong)


def test_requirements_hold_nothing_the_lock_does_not():
    lock = _parse_pins(LOCK)
    extra = sorted(set(_parse_pins(REQUIREMENTS)) - set(lock))
    assert not extra, "in webapp/requirements.txt but not in the lock: " + ", ".join(extra)


def test_requirements_are_all_pinned():
    loose = []
    for raw in REQUIREMENTS.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        req = Requirement(line)
        if not any(s.operator == "==" for s in req.specifier):
            loose.append(line)
    assert not loose, "not ==-pinned in webapp/requirements.txt: " + ", ".join(loose)


# --- The Dockerfile ------------------------------------------------------------

def _dockerfile_lines() -> list[str]:
    """Dockerfile instruction lines with comments and line continuations folded."""
    text = DOCKERFILE.read_text(encoding="utf-8").replace("\\\n", " ")
    return [ln.strip() for ln in text.splitlines()
            if ln.strip() and not ln.lstrip().startswith("#")]


def test_base_image_is_pinned_by_digest():
    """A floating `python:3.11-slim` means two builds of one commit can differ."""
    froms = [ln for ln in _dockerfile_lines() if ln.upper().startswith("FROM ")]
    assert froms, "no FROM in the Dockerfile"
    for ln in froms:
        assert "@sha256:" in ln, f"base image not digest-pinned: {ln}"


def test_dockerfile_has_a_healthcheck():
    assert any(ln.upper().startswith("HEALTHCHECK ") for ln in _dockerfile_lines())
    assert "/healthz" in DOCKERFILE.read_text(encoding="utf-8"), \
        "the HEALTHCHECK should poll /healthz"


def test_dockerfile_has_no_user_directive():
    """The entrypoint drops privileges. A USER line would also make `docker exec` (the
    sqlite3 backup) run as that user, below the root-owned files in /data."""
    offenders = [ln for ln in _dockerfile_lines() if ln.upper().startswith("USER ")]
    assert not offenders, f"USER directive would break the nightly docker exec: {offenders}"


def test_dockerfile_drops_privileges_via_the_entrypoint():
    text = DOCKERFILE.read_text(encoding="utf-8")
    assert "entrypoint.sh" in text, "the Dockerfile should invoke webapp/entrypoint.sh"
    entry = WEBAPP / "entrypoint.sh"
    assert entry.exists(), "webapp/entrypoint.sh is missing"
    body = entry.read_text(encoding="utf-8")
    for token in ("PUID", "PGID", "exec "):
        assert token in body, f"entrypoint.sh does not mention {token}"


def test_entrypoint_is_in_the_deploy_bundle():
    from webapp.tests._helpers import load_module_at
    mod = load_module_at(WEBAPP / "deploy" / "make_bundle.py", "make_bundle")
    assert mod._included(Path("webapp/entrypoint.sh")), \
        "make_bundle excludes webapp/entrypoint.sh — the image would have no entrypoint"


def test_entrypoint_is_invoked_through_sh_not_the_exec_bit():
    """The bundle stores entrypoint.sh at mode 0644 (make_bundle._normalise())."""
    entry_lines = [ln for ln in _dockerfile_lines()
                   if ln.upper().startswith(("ENTRYPOINT", "CMD")) and "entrypoint.sh" in ln]
    assert entry_lines, "no ENTRYPOINT/CMD referencing entrypoint.sh"
    assert all("sh" in ln.split("entrypoint.sh")[0] for ln in entry_lines), \
        f"entrypoint.sh must be invoked via sh (no exec bit in the bundle): {entry_lines}"


def test_image_installs_the_sqlite3_cli():
    """The image installs the sqlite3 CLI the backup runs through `docker exec`."""
    installs = [ln for ln in DOCKERFILE.read_text(encoding="utf-8").splitlines()
                if "apt-get install" in ln]
    assert any("sqlite3" in ln.split() for ln in installs)


def test_config_output_dirs_exist_before_the_app_user_imports_config():
    """`import config` creates its output directories, which PUID cannot create in the
    root-owned /app/bushchorus."""
    dirs = ("local/results", "local/clips", "local/reports", "local/models/perch", "models")
    made = " ".join(ln for ln in _dockerfile_lines() if "mkdir" in ln)
    assert made, "the image must pre-create config.py's output dirs"
    assert not [d for d in dirs if d not in made], \
        f"output dirs not all created in the Dockerfile: {made}"
    # The entrypoint chowns them, since PUID is known only at run time.
    entry = (WEBAPP / "entrypoint.sh").read_text(encoding="utf-8")
    assert "chown" in entry and all(d in entry for d in dirs), \
        "entrypoint.sh must chown config.py's output dirs to PUID:PGID"


# --- .dockerignore vs the COPY sources -----------------------------------------
# .dockerignore excludes models/, and the Dockerfile COPYs CSVs from under it.

DOCKERIGNORE = BIRDNET_DIR / ".dockerignore"


def _dockerignore_patterns() -> list[str]:
    return [ln.strip() for ln in DOCKERIGNORE.read_text(encoding="utf-8").splitlines()
            if ln.strip() and not ln.strip().startswith("#")]


def _excluded(rel: str, patterns: list[str]) -> bool:
    """Whether *patterns* exclude *rel* from the build context: a small model of Docker's
    rules, the last matching pattern deciding. A new pattern form in .dockerignore needs
    adding here."""
    from fnmatch import fnmatch
    path = PurePosixPath(rel)
    prefixes = [str(path)] + [str(p) for p in path.parents if str(p) != "."]
    state = False
    for pat in patterns:
        neg = pat.startswith("!")
        p = pat.lstrip("!").rstrip("/")
        if p.startswith("**/"):
            hit = any(fnmatch(PurePosixPath(x).name, p[3:]) or fnmatch(x, p[3:])
                      for x in prefixes)
        else:
            hit = any(fnmatch(x, p) for x in prefixes)
        if hit:
            state = not neg
    return state


def _dockerfile_copy_sources() -> list[str]:
    """Context-relative sources of every COPY (all but the final destination arg)."""
    srcs = []
    for ln in _dockerfile_lines():
        if not ln.upper().startswith("COPY "):
            continue
        parts = [p for p in ln.split()[1:] if not p.startswith("--")]
        srcs.extend(parts[:-1])                       # last arg is the destination
    return srcs


def test_no_copy_source_is_excluded_by_dockerignore():
    patterns = _dockerignore_patterns()
    dropped = [s for s in _dockerfile_copy_sources()
               if not s.endswith("/") and _excluded(s, patterns)]
    assert not dropped, (
        ".dockerignore excludes Dockerfile COPY sources — re-include them: "
        + ", ".join(dropped))


def test_dockerignore_excludes_the_deploy_folder():
    """webapp/deploy/ holds the git-ignored compose overlay with the tunnel token; the
    Dockerfile's `COPY webapp/ webapp/` must not reach it."""
    patterns = _dockerignore_patterns()
    for rel in ("webapp/deploy/compose.local.yml", "webapp/deploy/deploy.local.env",
                "webapp/deploy/build.tar.gz"):
        assert _excluded(rel, patterns), f"{rel} is in the build context"


def test_dockerignore_excludes_models_files_not_re_included():
    """models/perch/embeddings.npy stands for any file the `!` patterns do not re-include."""
    patterns = _dockerignore_patterns()
    assert _excluded("models/perch/embeddings.npy", patterns), \
        "models/ is no longer excluded — the build context would carry ~584 MB"


# --- compose -------------------------------------------------------------------

COMPOSE_FILES = [WEBAPP / "docker-compose.yml", WEBAPP / "deploy" / "compose.yml"]


@pytest.mark.parametrize("path", COMPOSE_FILES, ids=lambda p: p.name)
def test_compose_documents_the_puid_pgid_knob(path):
    text = path.read_text(encoding="utf-8")
    assert "PUID" in text and "PGID" in text


def test_generic_compose_has_no_unbuildable_build_stanza():
    """docker-compose.yml must reference the prebuilt image and document the bundle
    build command: a `build:` stanza cannot resolve this Dockerfile's COPY sources."""
    text = (WEBAPP / "docker-compose.yml").read_text(encoding="utf-8")
    lines = [ln.split("#", 1)[0].rstrip() for ln in text.splitlines()]
    assert not any(ln.strip().startswith("build:") for ln in lines), \
        "the build: stanza cannot resolve this Dockerfile's COPY sources"
    assert "make_bundle.py" in text, \
        "docker-compose.yml should give the build command that does work"


def test_generic_compose_has_no_dead_deploy_bind_sources():
    """Docker creates a missing bind source as an empty directory, and ./_deploy/ is not
    in the repo."""
    text = (WEBAPP / "docker-compose.yml").read_text(encoding="utf-8")
    live = "\n".join(ln.split("#", 1)[0] for ln in text.splitlines())
    assert "./_deploy/" not in live, "dead ./_deploy bind source in docker-compose.yml"


# --- Mount readability and the deploy owner ids --------------------------------

def test_entrypoint_falls_back_to_root_when_the_mounts_are_unreadable():
    """The entrypoint probes the mounts as PUID before dropping privileges."""
    text = (WEBAPP / "entrypoint.sh").read_text()
    for mount in ("/app/bushchorus/local/results", "/app/bushchorus/local/clips",
                  "/app/bushchorus/local/reports", "/audio"):
        assert mount in text, f"entrypoint.sh must probe {mount} before dropping privileges"
    assert "WARNING" in text, "an unreadable mount must be logged as a WARNING"
    # Text after the first WARNING is the root branch, which execs uvicorn without setpriv.
    fallback = text[text.index("WARNING"):]
    assert "exec uvicorn webapp.app:app" in fallback, (
        "the unreadable-mount path must exec uvicorn as root (not via setpriv)")


def test_deploy_compose_carries_the_owner_id_lines():
    """deploy/compose.yml sets PUID and PGID on uncommented lines, each with a value."""
    text = (WEBAPP / "deploy" / "compose.yml").read_text()
    live = [ln.strip() for ln in text.splitlines() if not ln.strip().startswith("#")]
    for key in ("PUID", "PGID"):
        setting = [ln for ln in live if ln.startswith(f"{key}:")]
        assert setting, f"deploy compose must set {key} on a live line"
        value = setting[0].split(":", 1)[1].strip().strip('"')
        assert value, f"deploy compose must give {key} a value (a <placeholder> is fine)"


def test_deploy_compose_is_publishable():
    """The template compose file holds no old app name or host volume paths."""
    text = (WEBAPP / "deploy" / "compose.yml").read_text()
    assert "audiomoth" not in text.lower(), (
        "the app is called bushchorus; 'audiomoth' names only the recorder now"
    )
    assert "/volume1/" not in text, (
        "private NAS paths belong in the untracked compose.local.yml, not the template"
    )
