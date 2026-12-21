"""Tests that the deploy bundle and Dockerfile ship the species tables and modules the webapp reads.

The rest of the suite runs against the source tree, so a file the image lacks fails only here.
A curated table under config.MODELS is required; a site-built one under config.PERCH_TABLES
is optional and travels under local/ in the archive.
"""
import functools
import importlib.util
import os
import re
import subprocess
import tarfile
import tempfile
from pathlib import Path

import pytest

import config
from webapp.tests._helpers import load_module_at

BIRDNET_DIR = Path(config.__file__).resolve().parent
WEBAPP = BIRDNET_DIR / "webapp"
DEPLOY = WEBAPP / "deploy"


def _load_make_bundle():
    """The deploy/make_bundle.py script, loaded as a module."""
    return load_module_at(DEPLOY / "make_bundle.py", "make_bundle")


@functools.lru_cache(maxsize=None)
def _config_under_another_root():
    """A copy of config executed with BUSHCHORUS_LOCAL_DIR set to a fresh folder, to tell
    a path that follows the root from one that stays with the code. The imported config
    keeps its values."""
    root = Path(tempfile.mkdtemp()) / "site"
    before = os.environ.get("BUSHCHORUS_LOCAL_DIR")
    os.environ["BUSHCHORUS_LOCAL_DIR"] = str(root)
    try:
        spec = importlib.util.spec_from_file_location("config_under_root", config.__file__)
        assert spec is not None and spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    finally:
        if before is None:
            del os.environ["BUSHCHORUS_LOCAL_DIR"]
        else:
            os.environ["BUSHCHORUS_LOCAL_DIR"] = before
    return mod


def _archive_name(name: str) -> tuple[str, bool]:
    """A config.<name>() path's member name in the bundle and whether it is optional: a
    site-built table follows the local/ root and travels as `local/<path under it>`, a
    curated one stays with the code and travels at its path under bushchorus/."""
    p = getattr(config, name)()
    other = _config_under_another_root()
    if other.LOCAL in getattr(other, name)().parents:
        return f"local/{p.relative_to(config.LOCAL)}", True
    return str(p.relative_to(BIRDNET_DIR)), False


def _models_maps_webapp_reads() -> dict[str, Path]:
    """The no-argument config.*_path() results under config.MODELS or config.PERCH_TABLES
    that webapp code calls. Found by a regex, which matches only a literal
    `config.<name>_path()` call."""
    names = set()
    for py in WEBAPP.rglob("*.py"):
        if "tests" in py.parts or "deploy" in py.parts:
            continue
        for m in re.finditer(r"config\.([a-z_]+_path)\(\s*\)", py.read_text()):
            names.add(m.group(1))
    out: dict[str, Path] = {}
    for n in sorted(names):
        fn = getattr(config, n, None)
        if fn is None:
            continue
        p = fn()
        if config.MODELS in p.parents or config.PERCH_TABLES in p.parents:
            out[n] = p
    return out


def test_there_is_at_least_one_models_map_to_check():
    # An empty scan would let the two tests below pass with nothing checked.
    maps = _models_maps_webapp_reads()
    assert maps, (
        "expected the webapp to read at least one models/ config map via "
        "config.*_path(); the scanner found none — has the read surface changed?")
    kinds = {_archive_name(name)[1] for name in maps}
    assert kinds == {True, False}, "expected both a curated and a site-built table"


def test_models_maps_are_in_the_deploy_bundle():
    """Every map the webapp reads is in the bundle; an optional one only when the checkout
    has it."""
    make_bundle = _load_make_bundle()
    with tempfile.TemporaryDirectory() as d:
        tarball = Path(d) / "build.tar.gz"
        make_bundle.build_tarball(tarball)
        members = set(tarfile.open(tarball).getnames())
    for name, p in _models_maps_webapp_reads().items():
        member, optional = _archive_name(name)
        if optional:
            assert str(p.relative_to(config.LOCAL)) in make_bundle.OPTIONAL_CONTEXT_FILES, member
            assert (member in members) == p.exists(), member
            continue
        assert member in members, (
            f"config.{name}() -> {member} is read by the webapp but is MISSING from the "
            f"deploy bundle; add it to CONTEXT_FILES in webapp/deploy/make_bundle.py")


def _export_ignored(rels: list[str]) -> set[str]:
    """The paths in *rels* that `git archive` omits: export-ignore set, or untracked."""
    if not (BIRDNET_DIR.parent / ".git").exists():
        pytest.skip("not a git checkout")
    attrs = subprocess.run(["git", "check-attr", "export-ignore", "--", *rels],
                           cwd=BIRDNET_DIR, capture_output=True, text=True, check=True).stdout
    tracked = set(subprocess.run(["git", "ls-files", "--", *rels], cwd=BIRDNET_DIR,
                                 capture_output=True, text=True, check=True).stdout.split())
    ignored = {ln.split(": ")[0] for ln in attrs.splitlines() if ln.endswith(": set")}
    return ignored | (set(rels) - tracked)


def test_every_required_bundle_file_is_in_a_fresh_clone():
    make_bundle = _load_make_bundle()
    assert _export_ignored(make_bundle.CONTEXT_FILES) == set()
    assert _export_ignored(["no-such-file.py"]) == {"no-such-file.py"}


def test_the_local_folder_ships_only_its_readme():
    """local/README.md is tracked and exported, so the folder exists for the Dockerfile's
    COPY; everything beside it is export-ignored."""
    assert _export_ignored(["local/README.md"]) == set()
    assert _export_ignored(["local/deployments.local.toml", "local/results/x"]) == {
        "local/deployments.local.toml", "local/results/x"}


def test_the_local_registry_is_an_optional_bundle_file_with_a_copy_line():
    make_bundle = _load_make_bundle()
    rel = str(config.LOCAL_REGISTRY.relative_to(config.LOCAL))
    assert rel in make_bundle.OPTIONAL_CONTEXT_FILES
    with tempfile.TemporaryDirectory() as d:
        tarball = Path(d) / "build.tar.gz"
        make_bundle.build_tarball(tarball)
        names = tarfile.open(tarball).getnames()
        assert (f"local/{rel}" in names) == config.LOCAL_REGISTRY.exists()
        assert "local/README.md" in names
    # The folder is copied whole; .dockerignore chooses the files.
    copies = [ln.split() for ln in (BIRDNET_DIR / "webapp" / "Dockerfile").read_text().splitlines()
              if ln.startswith("COPY ")]
    assert config.EXAMPLE_REGISTRY.name in make_bundle.CONTEXT_FILES
    assert ["COPY", "local/", "local/"] in copies
    ignore = (BIRDNET_DIR / ".dockerignore").read_text().splitlines()
    assert "local/*" in ignore
    for rel in make_bundle.OPTIONAL_CONTEXT_FILES + ["README.md"]:
        assert f"!local/{rel}" in ignore, rel


def _bundle_from_a_copy(make_bundle, monkeypatch, tmp_path, without: str = "") -> set[str]:
    """The member names of a bundle built from a copy of the tree's build inputs whose
    local/ holds only the README, less *without*."""
    import shutil
    root = tmp_path / "bushchorus"
    shutil.copytree(BIRDNET_DIR / "webapp", root / "webapp",
                    ignore=shutil.ignore_patterns("tests", "deploy", "__pycache__"))
    for r in make_bundle.CONTEXT_FILES:
        if r != without:
            (root / r).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(BIRDNET_DIR / r, root / r)
    monkeypatch.setattr(make_bundle, "BIRDNET_DIR", root)
    monkeypatch.setattr(make_bundle, "WEBAPP_DIR", root / "webapp")
    monkeypatch.setattr(make_bundle, "LOCAL_DIR", root / "local")
    tarball = tmp_path / "build.tar.gz"
    make_bundle.build_tarball(tarball)
    return set(tarfile.open(tarball).getnames())


def test_an_optional_map_is_absent_from_the_bundle_when_the_checkout_lacks_it(monkeypatch,
                                                                            tmp_path):
    make_bundle = _load_make_bundle()
    rel = make_bundle.OPTIONAL_CONTEXT_FILES[0]
    members = _bundle_from_a_copy(make_bundle, monkeypatch, tmp_path)
    assert f"local/{rel}" not in members
    assert "local/README.md" in members


@pytest.mark.parametrize("path_fn", ["species_class_path", "species_common_path"])
def test_a_checkout_without_a_site_species_table_builds_a_bundle(path_fn, monkeypatch,
                                                                 tmp_path):
    make_bundle = _load_make_bundle()
    member, optional = _archive_name(path_fn)
    assert optional
    assert member not in _bundle_from_a_copy(make_bundle, monkeypatch, tmp_path)


def _dockerfile_copies(rel: str, copy_sources: list[str]) -> bool:
    """Whether a COPY source names *rel* or a directory above it."""
    return any(rel == s or (s.endswith("/") and rel.startswith(s)) for s in copy_sources)


def test_models_maps_are_copied_by_the_dockerfile():
    sources = []
    for ln in (WEBAPP / "Dockerfile").read_text().splitlines():
        if ln.strip().startswith("COPY"):
            sources.extend(ln.split()[1:-1])
    for name in _models_maps_webapp_reads():
        member, _optional = _archive_name(name)
        assert _dockerfile_copies(member, sources), (
            f"config.{name}() -> {member} is read by the webapp but no Dockerfile COPY "
            f"ships it into the image; add it to a COPY line in webapp/Dockerfile")


# --- Pipeline modules the webapp imports -------------------------------------------
# A module missing from the image stops the app at import.

_IMPORT_RE = re.compile(r"^(?:import|from)\s+([A-Za-z_][A-Za-z0-9_]*)\b", re.M)


def _pipeline_modules_webapp_imports() -> dict[str, Path]:
    """The bushchorus/ and bushchorus/scripts/ modules a webapp/*.py file imports at column 0."""
    found: dict[str, Path] = {}
    for py in sorted(WEBAPP.glob("*.py")):
        for name in _IMPORT_RE.findall(py.read_text()):
            for candidate in (BIRDNET_DIR / f"{name}.py", BIRDNET_DIR / "scripts" / f"{name}.py"):
                if candidate.exists():
                    found[name] = candidate
    return found


def test_there_is_at_least_one_pipeline_module_to_check():
    assert "config" in _pipeline_modules_webapp_imports()


def test_pipeline_modules_are_in_the_deploy_bundle():
    make_bundle = _load_make_bundle()
    with tempfile.TemporaryDirectory() as d:
        tarball = Path(d) / "build.tar.gz"
        make_bundle.build_tarball(tarball)
        members = set(tarfile.open(tarball).getnames())
    for name, p in _pipeline_modules_webapp_imports().items():
        rel = str(p.relative_to(BIRDNET_DIR))
        assert rel in members, (
            f"webapp imports `{name}` ({rel}) but it is MISSING from the deploy bundle — "
            f"the container dies at import; add it to CONTEXT_FILES in "
            f"webapp/deploy/make_bundle.py")


def test_pipeline_modules_are_copied_by_the_dockerfile():
    copy_lines = " ".join(
        ln for ln in (WEBAPP / "Dockerfile").read_text().splitlines()
        if ln.strip().startswith("COPY"))
    for name, p in _pipeline_modules_webapp_imports().items():
        rel = str(p.relative_to(BIRDNET_DIR))
        assert rel in copy_lines, (
            f"webapp imports `{name}` ({rel}) but no Dockerfile COPY ships it into the "
            f"image; add it to a COPY line in webapp/Dockerfile")
