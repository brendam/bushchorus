"""Tests for webapp/deploy/deploy.py against a mocked Portainer API (httpx.MockTransport)."""
from __future__ import annotations

import gzip
import io
import json
import tarfile
from pathlib import Path

import httpx
import pytest

from webapp.tests._helpers import load_module_at

DEPLOY = Path(__file__).resolve().parents[1] / "deploy"
dep = load_module_at(DEPLOY / "deploy.py", "deploy_script")


def _target(tmp_path, compose="services:\n  review:\n    image: x:latest\n"):
    f = tmp_path / "compose.local.yml"
    f.write_text(compose)
    return dep.Target("http://portainer", "http://app", 1, "bushchorus", "bushchorus",
                      "bushchorus:latest", f)


def _client(handler) -> httpx.Client:
    return httpx.Client(base_url="http://portainer", transport=httpx.MockTransport(handler))


def _inspect(workdir=None, entrypoint=None, mounts=()):
    """A container inspect body. The working directory and entrypoint default to the
    Dockerfile's."""
    image_workdir, image_entrypoint = dep.image_paths(dep.DOCKERFILE.read_text())
    return {"Config": {"WorkingDir": workdir or image_workdir,
                       "Entrypoint": entrypoint or image_entrypoint},
            "Mounts": [{"Destination": m} for m in mounts]}


def _portainer(stack_file: str, *, stacks=None, containers=None, inspect=None):
    """A MockTransport handler serving the GETs read_plan() makes. Any other path answers 404."""
    stacks = stacks if stacks is not None else [{"Id": 20, "Name": "bushchorus", "EndpointId": 1}]
    containers = containers if containers is not None else [
        {"Id": "abc123def456", "Names": ["/bushchorus"], "Image": "sha256:old"}]
    inspect = inspect if inspect is not None else _inspect()
    def handler(req: httpx.Request) -> httpx.Response:
        p = req.url.path
        if p == "/api/status":
            return httpx.Response(200, json={"Version": "2.45.0"})
        if p == "/api/stacks":
            return httpx.Response(200, json=stacks)
        if p == "/api/stacks/20/file":
            return httpx.Response(200, json={"StackFileContent": stack_file})
        if p == "/api/endpoints/1/docker/containers/json":
            return httpx.Response(200, json=containers)
        if p == "/api/endpoints/1/docker/containers/abc123def456/json":
            return httpx.Response(200, json=inspect)
        return httpx.Response(404, text=p)
    return handler


def test_local_env_file_is_read_and_the_environment_wins(tmp_path, monkeypatch):
    f = tmp_path / "deploy.local.env"
    f.write_text('# c\nPORTAINER_URL="http://nas:9000"\nAPP_URL=http://nas:8000\nSTACK_NAME=bushchorus\n')
    monkeypatch.setenv("APP_URL", "http://other:8000")
    env = dep.load_local_env(f)
    assert env["PORTAINER_URL"] == "http://nas:9000" and env["APP_URL"] == "http://other:8000"
    t = dep.Target.from_env(env)
    assert t.endpoint_id == 1 and t.image_tag == "bushchorus:latest"
    assert t.compose_file.name == "compose.local.yml"


def test_missing_config_exits_with_the_names(tmp_path):
    with pytest.raises(SystemExit, match="PORTAINER_URL, APP_URL"):
        dep.Target.from_env({"STACK_NAME": "x"})


def test_auto_mode_is_stack_when_the_compose_file_differs_else_recreate(tmp_path, monkeypatch):
    monkeypatch.setattr(dep.httpx, "get",
                        lambda url, timeout: httpx.Response(
                            200, json={"version": "old 2026-09-01"}))
    t = _target(tmp_path)
    with _client(_portainer(t.compose_file.read_text())) as c:
        same = dep.read_plan(c, t, "new 2026-09-05", "auto")
    assert same.mode == "recreate" and not same.stack_file_differs
    assert same.stack_id == 20 and same.container_id == "abc123def456"
    assert same.live_version == "old 2026-09-01"
    changed = "services:\n  review:\n    image: x:latest\n    environment:\n      A: b\n"
    with _client(_portainer(changed)) as c:
        diff = dep.read_plan(c, t, "new 2026-09-05", "auto")
    assert diff.mode == "stack" and diff.stack_file_differs
    # trailing whitespace and blank lines do not count as a difference
    with _client(_portainer(t.compose_file.read_text().rstrip() + "   \n\n")) as c:
        assert dep.read_plan(c, t, "v", "auto").mode == "recreate"
    # an explicit mode is kept when the compose files match
    with _client(_portainer(t.compose_file.read_text())) as c:
        assert dep.read_plan(c, t, "v", "stack").mode == "stack"


def test_image_paths_reads_the_last_workdir_and_the_exec_entrypoint():
    text = 'FROM python\nWORKDIR /build\nWORKDIR /app/code\nENTRYPOINT ["sh", "/app/code/run.sh"]\n'
    assert dep.image_paths(text) == ("/app/code", ["sh", "/app/code/run.sh"])


def test_stale_paths_names_what_a_recreate_would_carry_over():
    image = ("/app/code", ["sh", "/app/code/run.sh"])
    same = _inspect("/app/code", ["sh", "/app/code/run.sh"], ["/data", "/app/code/models"])
    assert dep.stale_paths(same, *image) == []
    old = _inspect("/app/old", ["sh", "/app/old/run.sh"], ["/data", "/app/old/models"])
    stale = dep.stale_paths(old, *image)
    assert len(stale) == 3
    assert any("/app/old/run.sh" in s for s in stale)
    assert any("/app/old/models" in s for s in stale)
    assert not any("/data" in s for s in stale)


def test_auto_mode_is_stack_when_the_container_holds_paths_the_image_lacks(tmp_path,
                                                                           monkeypatch):
    monkeypatch.setattr(dep.httpx, "get",
                        lambda url, timeout: httpx.Response(200, json={"version": "old"}))
    t = _target(tmp_path)
    old = _inspect("/app/old", ["sh", "/app/old/run.sh"])
    with _client(_portainer(t.compose_file.read_text(), inspect=old)) as c:
        plan = dep.read_plan(c, t, "new", "auto")
        asked = dep.read_plan(c, t, "new", "recreate")
    assert plan.mode == "stack" and not plan.stack_file_differs and len(plan.stale) == 2
    assert asked.mode == "recreate" and asked.stale == plan.stale


def test_refusal_covers_a_recreate_and_a_compose_file_that_keeps_a_stale_mount(tmp_path):
    t = _target(tmp_path, compose="services:\n  review:\n    volumes:\n"
                                  "      - /volume1/x:/app/old/models:ro\n")
    plan = dep.Plan("2.45.0", 20, False, "abc", "sha256:old", "old", "new", "recreate",
                    stale=["entrypoint ['sh', '/app/old/run.sh']"])
    assert "--mode stack" in dep.refusal(plan, t)
    plan.mode = "stack"
    assert dep.refusal(plan, t) is None
    plan.stale = ["mount /app/old/models"]
    assert "/app/old/models" in dep.refusal(plan, t)
    plan.stale = []
    assert dep.refusal(plan, t) is None


def test_plan_refuses_an_ambiguous_stack_or_container(tmp_path, monkeypatch):
    monkeypatch.setattr(dep.httpx, "get",
                        lambda url, timeout: httpx.Response(200, json={"version": "v"}))
    t = _target(tmp_path)
    with _client(_portainer("x", stacks=[])) as c, pytest.raises(SystemExit, match="found 0"):
        dep.read_plan(c, t, "v", "auto")
    with _client(_portainer(t.compose_file.read_text(), containers=[])) as c, \
            pytest.raises(SystemExit, match="found 0"):
        dep.read_plan(c, t, "v", "auto")


def test_plan_survives_an_unreachable_app(tmp_path, monkeypatch):
    def boom(url, timeout):
        raise httpx.ConnectError("down")
    monkeypatch.setattr(dep.httpx, "get", boom)
    t = _target(tmp_path)
    with _client(_portainer(t.compose_file.read_text())) as c:
        assert dep.read_plan(c, t, "v", "auto").live_version == "unreachable"


def test_build_image_streams_the_build_and_returns_the_image_id(tmp_path, capsys):
    t = _target(tmp_path)
    tarball = tmp_path / "build.tar.gz"
    tarball.write_bytes(b"tar-bytes")
    seen = {}
    def handler(req: httpx.Request) -> httpx.Response:
        seen.update(path=req.url.path, params=dict(req.url.params),
                    ctype=req.headers["content-type"], body=req.read())
        lines = [{"stream": "Step 1/9 : FROM python\n"}, {"stream": "Successfully built\n"},
                 {"aux": {"ID": "sha256:" + "f" * 64}}]
        return httpx.Response(200, content="\n".join(json.dumps(m) for m in lines))
    with _client(handler) as c:
        image = dep.build_image(c, t, tarball)
    assert image.startswith("sha256:ffff")
    assert seen["path"] == "/api/endpoints/1/docker/build"
    assert seen["params"] == {"t": "bushchorus:latest", "dockerfile": "Dockerfile"}
    assert seen["ctype"] == "application/x-tar" and seen["body"] == b"tar-bytes"
    assert "Step 1/9" in capsys.readouterr().out


def test_build_image_fails_on_an_error_line_even_with_http_200(tmp_path):
    t = _target(tmp_path)
    tarball = tmp_path / "build.tar.gz"
    tarball.write_bytes(b"x")
    def handler(req):
        return httpx.Response(200, content=json.dumps({"stream": "Step 3/9\n"}) + "\n" +
                              json.dumps({"errorDetail": {"message": "no such file"},
                                          "error": "COPY failed: no such file"}))
    with _client(handler) as c, pytest.raises(SystemExit, match="COPY failed"):
        dep.build_image(c, t, tarball)
    def no_id(req):
        return httpx.Response(200, content=json.dumps({"stream": "hi\n"}))
    with _client(no_id) as c, pytest.raises(SystemExit, match="without an image id"):
        dep.build_image(c, t, tarball)


def test_redeploy_stack_puts_the_local_compose_file_and_recreate_posts(tmp_path):
    t = _target(tmp_path, compose="services:\n  review:\n    image: bushchorus:latest\n")
    calls = []
    def handler(req: httpx.Request) -> httpx.Response:
        calls.append((req.method, req.url.path, dict(req.url.params),
                      json.loads(req.read() or b"{}")))
        return httpx.Response(200, json={})
    plan = dep.Plan("2.45.0", 20, True, "abc123def456", "sha256:old", "old", "new", "stack")
    with _client(handler) as c:
        dep.redeploy(c, t, plan)
    m, p, q, body = calls[-1]
    assert (m, p, q) == ("PUT", "/api/stacks/20", {"endpointId": "1"})
    assert body["StackFileContent"] == t.compose_file.read_text()
    assert body["Prune"] is False and body["PullImage"] is False and body["Env"] == []
    plan.mode = "recreate"
    with _client(handler) as c:
        dep.redeploy(c, t, plan)
    m, p, q, body = calls[-1]
    assert (m, p) == ("POST", "/api/docker/1/containers/abc123def456/recreate")
    assert body == {"PullImage": False}


def test_verify_polls_until_healthz_reports_the_bundle_version(tmp_path, monkeypatch):
    t = _target(tmp_path)
    answers = iter(["old 2026-09-01", "unreachable", "new 2026-09-05"])
    def fake_get(url, timeout):
        if url.endswith("/healthz"):
            v = next(answers)
            if v == "unreachable":
                raise httpx.ConnectError("restarting")
            return httpx.Response(200, json={"ok": True, "version": v})
        return httpx.Response(
            200, text='<p class="build-version">version new 2026-09-05 · reviewing as B</p>')
    monkeypatch.setattr(dep.httpx, "get", fake_get)
    naps = []
    cmds = dep.verify(t, "new 2026-09-05", tries=5, pause=0.1, sleep=naps.append)
    assert naps == [0.1, 0.1] and len(cmds) == 2 and cmds[0].endswith("/healthz")
    # a version that stays old exits naming both versions
    monkeypatch.setattr(dep.httpx, "get",
                        lambda url, timeout: httpx.Response(200, json={"version": "old"}))
    with pytest.raises(SystemExit, match="still reports 'old', expected 'new'"):
        dep.verify(t, "new", tries=2, pause=0, sleep=lambda s: None)


def test_verify_retries_an_index_page_that_times_out(tmp_path, monkeypatch):
    t = _target(tmp_path)
    index = []
    def fake_get(url, timeout):
        if url.endswith("/healthz"):
            return httpx.Response(200, json={"version": "new"})
        index.append(timeout)
        if len(index) < slow:
            raise httpx.ReadTimeout("timed out")
        return httpx.Response(200, text="version new")
    monkeypatch.setattr(dep.httpx, "get", fake_get)
    slow = 3
    assert len(dep.verify(t, "new", sleep=lambda s: None)) == 2 and len(index) == 3
    index.clear()
    slow = 99
    with pytest.raises(SystemExit, match="is live, but the index page did not answer"):
        dep.verify(t, "new", sleep=lambda s: None)
    assert len(index) == 3


def test_bundle_version_reads_the_baked_file_and_dirty_is_refused(tmp_path, monkeypatch):
    tb = tmp_path / "build.tar.gz"
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        data = b"abc1234 2026-09-05 (dirty)\n"
        info = tarfile.TarInfo("webapp/_version.txt")
        info.size = len(data)
        tar.addfile(info, io.BytesIO(data))
    tb.write_bytes(gzip.compress(buf.getvalue()))
    assert dep.bundle_version(tb) == "abc1234 2026-09-05 (dirty)"
    class FakeMB:
        @staticmethod
        def build_tarball(dest): pass
    monkeypatch.setattr(dep, "load_make_bundle", lambda: FakeMB)
    with pytest.raises(SystemExit, match="commit first"):
        dep.build_bundle(tb)


def test_decide_nothing_env_only_or_full():
    def P(live, differs, mode="auto"):
        return dep.Plan("2.45.0", 20, differs, "c", "i", live, "new", mode)
    assert dep.decide(P("new", False)) == (False, None)
    assert dep.decide(P("new", True)) == (False, "stack")  # env-only deploy
    assert dep.decide(P("old", False, "recreate")) == (True, "recreate")
    assert dep.decide(P("old", True, "stack")) == (True, "stack")


def test_others_active_lists_everyone_but_the_deployer_within_the_window():
    snap = {"me": "reviewer-a", "uptime_s": 900, "reviewers": [
        {"reviewer_id": "reviewer-a", "display": "Reviewer A", "seconds_since_request": 5,
         "seconds_since_save": 5, "last_path": "/api/activity"},
        {"reviewer_id": "alex", "display": "Alex", "seconds_since_request": 90,
         "seconds_since_save": 400, "last_path": "/species/X"},
        {"reviewer_id": "sam", "display": "Sam", "seconds_since_request": 3000,
         "seconds_since_save": None, "last_path": "/"},
    ]}
    busy = dep.others_active(snap, quiet_s=600)
    assert [b["display"] for b in busy] == ["Alex"]
    assert dep.others_active(snap, quiet_s=60) == []
    assert dep.others_active({"me": "b", "uptime_s": 1, "reviewers": []}, 600) == []


def test_plan_reads_activity_and_an_unreachable_endpoint_is_unknown(tmp_path, monkeypatch):
    def fake_get(url, timeout):
        if url.endswith("/healthz"):
            return httpx.Response(200, json={"version": "old"})
        if url.endswith("/api/activity"):
            return httpx.Response(200, json={"me": "reviewer-a", "uptime_s": 10, "reviewers": [
                {"reviewer_id": "alex", "display": "Alex", "seconds_since_request": 30,
                 "seconds_since_save": None, "last_path": "/"}]})
        raise AssertionError(url)
    monkeypatch.setattr(dep.httpx, "get", fake_get)
    t = _target(tmp_path)
    with _client(_portainer(t.compose_file.read_text())) as c:
        plan = dep.read_plan(c, t, "new", "auto")
    assert [b["display"] for b in dep.others_active(plan.activity, 600)] == ["Alex"]
    monkeypatch.setattr(dep.httpx, "get",
                        lambda url, timeout: (_ for _ in ()).throw(httpx.ConnectError("x")))
    with _client(_portainer(t.compose_file.read_text())) as c:
        plan = dep.read_plan(c, t, "new", "auto")
    assert plan.activity is None and dep.others_active(plan.activity, 600) == []


def test_prune_removes_only_unused_untagged_images_of_this_app(tmp_path):
    t = _target(tmp_path)
    workdir, _ = dep.image_paths(dep.DOCKERFILE.read_text())
    images = {"sha256:old": workdir, "sha256:held": workdir, "sha256:base": ""}
    deleted, asked = [], []
    def handler(req: httpx.Request) -> httpx.Response:
        p = req.url.path
        if p == "/api/endpoints/1/docker/containers/json":
            return httpx.Response(200, json=[{"ImageID": "sha256:held"}])
        if p == "/api/endpoints/1/docker/images/json":
            asked.append(json.loads(req.url.params["filters"]))
            return httpx.Response(200, json=[{"Id": i} for i in images])
        if req.method == "GET" and p.startswith("/api/endpoints/1/docker/images/"):
            return httpx.Response(200, json={"Config": {"WorkingDir": images[p.split("/")[-2]]}})
        if req.method == "DELETE":
            deleted.append(p.split("/")[-1])
            return httpx.Response(200, json=[])
        return httpx.Response(404, text=p)
    with _client(handler) as c:
        assert dep.prune_old_images(c, t, workdir) == ["sha256:old"]
    assert deleted == ["sha256:old"] and asked == [{"dangling": ["true"]}]
