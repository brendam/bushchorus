#!/usr/bin/env python
"""Deploy the review app to a Docker host through Portainer's HTTP API.

Builds the bundle, reads a plan, builds the image through Portainer's Docker proxy,
updates the stack or recreates the container, then checks that /healthz and the index
page report the bundle's version. Without --yes it stops after the plan. Every change
goes through Portainer, so Portainer records what is deployed.

Settings come from deploy.local.env (copied from deploy.env.example) or the environment.
The Portainer token is PORTAINER_TOKEN, else the macOS Keychain item named by KEYCHAIN_LABEL.

Usage:
    python webapp/deploy/deploy.py            # plan only
    python webapp/deploy/deploy.py --yes      # deploy
    python webapp/deploy/deploy.py --yes --mode stack
"""
import argparse
import importlib.util
import json
import os
import subprocess
import sys
import tarfile
import time
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from types import ModuleType

import httpx

DEPLOY_DIR = Path(__file__).resolve().parent
BIRDNET_DIR = DEPLOY_DIR.parent.parent
if str(BIRDNET_DIR) not in sys.path:
    sys.path.insert(0, str(BIRDNET_DIR))
import config  # noqa: E402  (the pipeline's config.py, for the local/ root)

TARBALL = DEPLOY_DIR / "build.tar.gz"
# This installation's compose file and deploy settings, under the local/ root.
OVERLAY_DIR = config.LOCAL / "webapp" / "deploy"
LOCAL_ENV = OVERLAY_DIR / "deploy.local.env"
DOCKERFILE = DEPLOY_DIR.parent / "Dockerfile"


def load_local_env(path: Path = LOCAL_ENV) -> dict[str, str]:
    """Settings from deploy.local.env. An environment variable named in _KEYS overrides the file."""
    values: dict[str, str] = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            values[k.strip()] = v.strip().strip('"').strip("'")
    values.update({k: v for k, v in os.environ.items() if k in _KEYS})
    return values


_KEYS = ("PORTAINER_URL", "PORTAINER_TOKEN", "APP_URL", "ENDPOINT_ID", "STACK_NAME",
         "CONTAINER_NAME", "IMAGE_TAG", "COMPOSE_FILE", "KEYCHAIN_LABEL")


@dataclass(frozen=True)
class Target:
    portainer_url: str
    app_url: str
    endpoint_id: int
    stack_name: str
    container_name: str
    image_tag: str
    compose_file: Path

    @classmethod
    def from_env(cls, env: dict[str, str]) -> "Target":
        missing = [k for k in ("PORTAINER_URL", "APP_URL", "STACK_NAME") if not env.get(k)]
        if missing:
            sys.exit(f"deploy: missing {', '.join(missing)} — set them in {LOCAL_ENV.name} "
                     f"(see deploy.env.example) or the environment")
        return cls(
            portainer_url=env["PORTAINER_URL"].rstrip("/"),
            app_url=env["APP_URL"].rstrip("/"),
            endpoint_id=int(env.get("ENDPOINT_ID", "1")),
            stack_name=env["STACK_NAME"],
            container_name=env.get("CONTAINER_NAME", env["STACK_NAME"]),
            image_tag=env.get("IMAGE_TAG", f"{env['STACK_NAME']}:latest"),
            compose_file=OVERLAY_DIR / env.get("COMPOSE_FILE", "compose.local.yml"),
        )


def token_from_keychain(label: str) -> str:
    """The Portainer access token from the macOS login keychain (never printed)."""
    try:
        out = subprocess.run(["security", "find-generic-password", "-l", label, "-w"],
                             capture_output=True, text=True, encoding="utf-8", timeout=10,
                             check=True)
    except (OSError, subprocess.CalledProcessError) as e:
        sys.exit(f"deploy: no keychain item {label!r} — create it in Keychain Access "
                 f"(kind: application password, account: any) or set PORTAINER_TOKEN ({e})")
    return out.stdout.strip()


def make_client(target: Target, token: str) -> httpx.Client:
    return httpx.Client(base_url=target.portainer_url, headers={"X-API-Key": token},
                        timeout=30)


def bundle_version(tarball: Path) -> str:
    """The app version in the bundle tarball, the string /healthz reports once it is deployed."""
    with tarfile.open(tarball) as tar:
        f = tar.extractfile("webapp/_version.txt")
        assert f is not None
        return f.read().decode().strip()


def load_make_bundle() -> ModuleType:
    """Load make_bundle.py from this directory by file path. The directory is not a package."""
    spec = importlib.util.spec_from_file_location("make_bundle", DEPLOY_DIR / "make_bundle.py")
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def build_bundle(tarball: Path = TARBALL) -> str:
    """Build the bundle tarball and return the version it carries."""
    load_make_bundle().build_tarball(tarball)
    version = bundle_version(tarball)
    if "(dirty)" in version or version == "unknown":
        sys.exit(f"deploy: bundle version is {version!r} — commit first; a deploy must be "
                 f"one commit")
    return version


@dataclass
class Plan:
    portainer_version: str
    stack_id: int
    stack_file_differs: bool
    container_id: str
    container_image: str
    live_version: str
    bundle_version: str
    mode: str
    activity: dict | None = None       # /api/activity, or None when it could not be read
    stale: list[str] = field(default_factory=list)   # stale_paths() of the running container


def image_paths(dockerfile: str) -> tuple[str, list[str]]:
    """The last WORKDIR and the exec-form ENTRYPOINT of a Dockerfile."""
    workdir, entrypoint = "", []
    for line in dockerfile.splitlines():
        word, _, rest = line.strip().partition(" ")
        if word == "WORKDIR":
            workdir = rest.strip()
        elif word == "ENTRYPOINT":
            entrypoint = json.loads(rest)
    return workdir, entrypoint


def stale_paths(inspect: dict, workdir: str, entrypoint: list[str]) -> list[str]:
    """What a recreate would carry over from the running container that the image no longer
    matches: its working directory, its entrypoint, and each mount beside *workdir* instead
    of under it. A recreate reuses the container's configuration, where a stack update
    takes the image's."""
    cfg = inspect.get("Config") or {}
    out = []
    if cfg.get("WorkingDir") != workdir:
        out.append(f"working directory {cfg.get('WorkingDir')!r}, image {workdir!r}")
    if cfg.get("Entrypoint") != entrypoint:
        out.append(f"entrypoint {cfg.get('Entrypoint')!r}, image {entrypoint!r}")
    code, parent = PurePosixPath(workdir), PurePosixPath(workdir).parent
    for m in inspect.get("Mounts") or []:
        dest = PurePosixPath(m.get("Destination", ""))
        if parent in dest.parents and code != dest and code not in dest.parents:
            out.append(f"mount {dest}")
    return out


def refusal(plan: Plan, target: Target) -> str | None:
    """Why this plan must not run, or None. A recreate is refused while the container holds
    stale paths, and a stack update while the local compose file still mounts one."""
    if not plan.stale:
        return None
    compose = target.compose_file.read_text(encoding="utf-8")
    kept = [s.removeprefix("mount ") for s in plan.stale
            if s.startswith("mount ") and s.removeprefix("mount ") in compose]
    if kept:
        return (f"{target.compose_file.name} still mounts {', '.join(kept)}, which the "
                "image's code folder does not hold; correct the mount targets first")
    if plan.mode == "recreate":
        return ("a recreate would keep the old container's paths ("
                + "; ".join(plan.stale) + "); use --mode stack")
    return None


def read_plan(client: httpx.Client, target: Target, version: str, mode: str) -> Plan:
    """The plan, read with GETs only: stack, container, live version and reviewer activity."""
    portainer_version = client.get("/api/status").raise_for_status().json()["Version"]
    stacks = client.get("/api/stacks").raise_for_status().json()
    matches = [s for s in stacks if s["Name"] == target.stack_name
               and s["EndpointId"] == target.endpoint_id]
    if len(matches) != 1:
        sys.exit(f"deploy: expected one stack named {target.stack_name!r} on endpoint "
                 f"{target.endpoint_id}, found {len(matches)}")
    stack_id = matches[0]["Id"]
    remote = client.get(f"/api/stacks/{stack_id}/file").raise_for_status().json()
    local = target.compose_file.read_text(encoding="utf-8")
    differs = _normalise_compose(remote["StackFileContent"]) != _normalise_compose(local)
    containers = client.get(f"/api/endpoints/{target.endpoint_id}/docker/containers/json",
                            params={"all": "1"}).raise_for_status().json()
    mine = [c for c in containers if f"/{target.container_name}" in c["Names"]]
    if len(mine) != 1:
        sys.exit(f"deploy: expected one container named {target.container_name!r}, "
                 f"found {len(mine)}")
    try:
        live = httpx.get(f"{target.app_url}/healthz", timeout=10).json()["version"]
    except (httpx.HTTPError, ValueError, KeyError):
        live = "unreachable"
    try:
        act = httpx.get(f"{target.app_url}/api/activity", timeout=10)
        snap = act.json() if act.status_code == 200 else None
    except (httpx.HTTPError, ValueError):
        snap = None
    inspect = client.get(f"/api/endpoints/{target.endpoint_id}/docker/containers/"
                         f"{mine[0]['Id']}/json").raise_for_status().json()
    stale = stale_paths(inspect, *image_paths(DOCKERFILE.read_text(encoding="utf-8")))
    if mode == "auto":
        mode = "stack" if differs or stale else "recreate"
    return Plan(portainer_version, stack_id, differs, mine[0]["Id"], mine[0]["Image"],
                live, version, mode, snap, stale)


QUIET_S = 600   # seconds another reviewer's last request counts as active


def others_active(snap: dict | None, quiet_s: int = QUIET_S) -> list[dict]:
    """Reviewers other than the deployer whose last request was within *quiet_s* seconds.
    Unknown activity (None) gives [], and the plan prints it as unknown."""
    if not snap:
        return []
    return [r for r in snap.get("reviewers", [])
            if r["reviewer_id"] != snap.get("me") and r["seconds_since_request"] <= quiet_s]


def _activity_line(snap: dict | None) -> str:
    if snap is None:
        return "activity: unknown (the app's /api/activity did not answer)"
    others = [r for r in snap["reviewers"] if r["reviewer_id"] != snap.get("me")]
    if not others:
        return f"activity: nobody else since the restart {snap['uptime_s']} s ago"
    return "activity: " + "; ".join(
        f"{r['display']} {r['seconds_since_request']} s ago"
        + (f" (saved {r['seconds_since_save']} s ago)" if r["seconds_since_save"] is not None
           else "") for r in others) + f" · uptime {snap['uptime_s']} s"


def decide(plan: Plan) -> tuple[bool, str | None]:
    """Whether an image build is needed, and the redeploy mode (None when nothing changed).
    A compose-only change is a stack update whatever --mode says."""
    image_needed = plan.live_version != plan.bundle_version
    if not image_needed and not plan.stack_file_differs:
        return False, None
    if not image_needed:
        return False, "stack"
    return True, plan.mode


def _normalise_compose(text: str) -> str:
    return "\n".join(line.rstrip() for line in text.strip().splitlines())


def build_image(client: httpx.Client, target: Target, tarball: Path) -> str:
    """Build target.image_tag from the tarball through Portainer's Docker proxy and return
    the image ID. The proxy passes the body through only as application/x-tar. Docker
    reports a build failure as an `error` line in an HTTP 200 stream."""
    image_id = ""
    with client.stream("POST", f"/api/endpoints/{target.endpoint_id}/docker/build",
                       params={"t": target.image_tag, "dockerfile": "Dockerfile"},
                       content=tarball.read_bytes(),
                       headers={"Content-Type": "application/x-tar"},
                       timeout=900) as r:
        r.raise_for_status()
        for raw in r.iter_lines():
            if not raw.strip():
                continue
            try:
                msg = json.loads(raw)
            except ValueError:
                print(raw)
                continue
            if "stream" in msg:
                print(msg["stream"], end="")
            if "aux" in msg and isinstance(msg["aux"], dict) and msg["aux"].get("ID"):
                image_id = msg["aux"]["ID"]
            if "error" in msg:
                sys.exit(f"deploy: image build failed — {msg['error']}")
    if not image_id:
        sys.exit("deploy: build stream ended without an image id")
    print(f"image {target.image_tag} = {image_id[:19]}")
    return image_id


def redeploy(client: httpx.Client, target: Target, plan: Plan) -> None:
    if plan.mode == "stack":
        body = {"StackFileContent": target.compose_file.read_text(encoding="utf-8"), "Env": [],
                "Prune": False, "PullImage": False}
        client.put(f"/api/stacks/{plan.stack_id}", params={"endpointId": target.endpoint_id},
                   json=body, timeout=300).raise_for_status()
        print(f"stack {target.stack_name} updated from {target.compose_file.name}")
    elif plan.mode == "recreate":
        client.post(f"/api/docker/{target.endpoint_id}/containers/{plan.container_id}/recreate",
                    json={"PullImage": False}, timeout=300).raise_for_status()
        print(f"container {target.container_name} recreated")
    else:
        sys.exit(f"deploy: unknown mode {plan.mode!r}")


def verify(target: Target, expected: str, *, tries: int = 40, pause: float = 3.0,
           sleep=time.sleep) -> list[str]:
    """Poll /healthz until it reports *expected*, then check that the index page footer
    shows it too. Returns the curl commands that repeat both checks."""
    health = f"{target.app_url}/healthz"
    cmds = [f"curl -s {health}"]
    seen = ""
    for _ in range(tries):
        try:
            seen = httpx.get(health, timeout=10).json().get("version", "")
        except (httpx.HTTPError, ValueError):
            seen = "unreachable"
        if seen == expected:
            break
        sleep(pause)
    else:
        sys.exit(f"deploy: /healthz still reports {seen!r}, expected {expected!r}")
    index = f"{target.app_url}/"
    cmds.append(f"curl -s {index} | grep -o 'build-version[^<]*'")
    for _ in range(3):
        try:
            html = httpx.get(index, timeout=60).text
            break
        except httpx.HTTPError:
            sleep(pause)
    else:
        sys.exit(f"deploy: {expected} is live, but the index page did not answer; "
                 "old images not removed")
    if f"version {expected}" not in html:
        sys.exit("deploy: /healthz is right but the index footer is not — cached template?")
    print(f"live: {expected}")
    return cmds


def prune_old_images(client: httpx.Client, target: Target, workdir: str) -> list[str]:
    """Delete this app's dangling images that no container uses, returning the removed image IDs.

    The Config.WorkingDir match against *workdir* is what leaves other apps' dangling images on
    the Docker host in place."""
    base = f"/api/endpoints/{target.endpoint_id}/docker"
    used = {c["ImageID"] for c in client.get(f"{base}/containers/json", params={"all": "true"})
            .raise_for_status().json()}
    removed = []
    for img in client.get(f"{base}/images/json",
                          params={"filters": json.dumps({"dangling": ["true"]})}
                          ).raise_for_status().json():
        if img["Id"] in used:
            continue
        cfg = client.get(f"{base}/images/{img['Id']}/json").raise_for_status().json()
        if (cfg.get("Config") or {}).get("WorkingDir") != workdir:
            continue
        r = client.delete(f"{base}/images/{img['Id']}", timeout=300)
        if r.is_success:
            removed.append(img["Id"])
        else:
            print(f"old image {img['Id'][7:19]} kept: {r.status_code} {r.text[:200]}")
    return removed


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--yes", action="store_true",
                    help="actually deploy (the go-ahead for THIS run); default is plan only")
    ap.add_argument("--mode", choices=("auto", "stack", "recreate"), default="auto")
    ap.add_argument("--force", action="store_true",
                    help="deploy even though another reviewer was active in the last "
                         f"{QUIET_S // 60} minutes (they will see a ~15 s outage)")
    args = ap.parse_args(argv)

    env = load_local_env()
    target = Target.from_env(env)
    if not target.compose_file.exists():
        sys.exit(f"deploy: {target.compose_file} missing")
    token = env.get("PORTAINER_TOKEN") or token_from_keychain(
        env.get("KEYCHAIN_LABEL", "Portainer"))

    version = build_bundle()
    with make_client(target, token) as client:
        plan = read_plan(client, target, version, args.mode)
        print(f"Portainer {plan.portainer_version} · stack #{plan.stack_id} "
              f"{target.stack_name} · container {plan.container_id[:12]} on "
              f"{plan.container_image[:19]}")
        print(f"live {plan.live_version!r} → bundle {plan.bundle_version!r} · compose file "
              f"{'DIFFERS from' if plan.stack_file_differs else 'matches'} the NAS copy · "
              f"mode {plan.mode}")
        image_needed, mode = decide(plan)
        if mode is None:
            print("nothing to deploy: the live app already runs this version and the "
                  "stack file matches")
            return
        plan.mode = mode
        print("image build needed" if image_needed else "env-only deploy: no image build, "
              "stack update with the local compose file")
        for line in plan.stale:
            print(f"the running container differs from the image: {line}")
        if why := refusal(plan, target):
            sys.exit(f"deploy: refusing — {why}")
        print(_activity_line(plan.activity))
        busy = others_active(plan.activity)
        if not args.yes:
            print("plan only — re-run with --yes after the go-ahead"
                  + (" (and --force: someone is reviewing)" if busy else ""))
            return
        if busy and not args.force:
            sys.exit("deploy: refusing — " + ", ".join(b["display"] for b in busy)
                     + " active within the last "
                     f"{QUIET_S // 60} min; wait, or --force to interrupt them")
        if image_needed:
            build_image(client, target, TARBALL)
        redeploy(client, target, plan)
    cmds = verify(target, version)
    print("verified with:\n  " + "\n  ".join(cmds))
    if image_needed:
        workdir, _ = image_paths(DOCKERFILE.read_text(encoding="utf-8"))
        try:
            with make_client(target, token) as client:
                removed = prune_old_images(client, target, workdir)
            print(f"old images removed: {len(removed)}")
        except httpx.HTTPError as e:
            print(f"old images not removed ({e}); the deploy itself is done")


if __name__ == "__main__":
    main()
