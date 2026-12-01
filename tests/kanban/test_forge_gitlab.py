# CUI // SP-CTI
"""tools/kanban/forge.py (it-gitlab-forge): the runner's `gh pr` calls for a GitLab-hosted external repo.

A fake GitLab REST API (stdlib http.server) stands in for the forge; every value is synthetic.
"""
from __future__ import annotations

import json
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
import yaml

from tools.kanban import forge

TOKEN = "glpat-SYNTHETIC-test-token-0001"
PROJECT = "icdev/icdev_tbm"
ROOT = Path(__file__).resolve().parents[2]


class _GitLab:
    def __init__(self):
        self.mrs: dict[int, dict] = {}
        self.notes: list = []
        self.auth_seen: list = []

    def handler(self):
        state = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, payload):
                data = json.dumps(payload).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def _route(self):
                state.auth_seen.append(self.headers.get("PRIVATE-TOKEN"))
                if self.headers.get("PRIVATE-TOKEN") != TOKEN:
                    self._send(401, {"message": "401 Unauthorized"})
                    return None, None
                u = urlparse(self.path)
                prefix = "/api/v4/projects/icdev%2Ficdev_tbm"
                if not u.path.startswith(prefix):
                    self._send(404, {"message": "404 Project Not Found"})
                    return None, None
                return u.path[len(prefix):], parse_qs(u.query)

            def _body(self):
                n = int(self.headers.get("Content-Length") or 0)
                return json.loads(self.rfile.read(n) or b"{}")

            def do_GET(self):
                path, q = self._route()
                if path is None:
                    return
                if path == "/merge_requests":
                    st = q.get("state", ["opened"])[0]
                    src = q.get("source_branch", [None])[0]
                    hits = [m for m in state.mrs.values() if (st == "all" or m["state"] == st)
                            and (src is None or m["source_branch"] == src)]
                    return self._send(200, sorted(hits, key=lambda m: m["created_at"], reverse=True))
                parts = path.strip("/").split("/")
                if len(parts) >= 2 and parts[0] == "merge_requests":
                    mr = state.mrs.get(int(parts[1]))
                    if not mr:
                        return self._send(404, {"message": "404 Not found"})
                    if len(parts) == 3 and parts[2] == "pipelines":
                        return self._send(200, [{"id": 7, "status": "success"}])
                    return self._send(200, mr)
                self._send(404, {"message": "404"})

            def do_POST(self):
                path, _ = self._route()
                if path is None:
                    return
                b = self._body()
                if path == "/merge_requests":
                    iid = len(state.mrs) + 1
                    mr = {"iid": iid, "web_url": f"http://127.0.0.1:8929/{PROJECT}/-/merge_requests/{iid}",
                          "source_branch": b["source_branch"], "target_branch": b["target_branch"],
                          "title": b["title"], "state": "opened", "draft": b["title"].startswith("Draft:"),
                          "created_at": f"2026-11-29T10:00:0{iid}Z", "merged_at": None}
                    state.mrs[iid] = mr
                    return self._send(201, mr)
                if path.endswith("/notes"):
                    state.notes.append(b["body"])
                    return self._send(201, {"id": 1})
                self._send(404, {"message": "404"})

            def do_PUT(self):
                path, _ = self._route()
                if path is None:
                    return
                b = self._body()
                mr = state.mrs[int(path.strip("/").split("/")[1])]
                if "target_branch" in b:
                    mr["target_branch"] = b["target_branch"]
                if b.get("state_event") == "close":
                    mr["state"] = "closed"
                self._send(200, mr)

        return H


@pytest.fixture
def gitlab(tmp_path, monkeypatch):
    gl = _GitLab()
    srv = ThreadingHTTPServer(("127.0.0.1", 0), gl.handler())
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    repo = tmp_path / "icdev_tbm"
    repo.mkdir()
    reg = {"repos": {"icdev_tbm": {"base_branch": "main", "root_env": "TEST_REPO_TBM", "forge": "gitlab",
                                   "gitlab_api": f"http://127.0.0.1:{srv.server_address[1]}/api/v4",
                                   "gitlab_project": PROJECT, "token_env": "TEST_GITLAB_TOKEN"},
                     "compass": {"base_branch": "main", "root_env": "TEST_REPO_COMPASS"}},
           "prefixes": {"tbm": "icdev_tbm", "prem-cpmp": "compass"}}
    monkeypatch.setattr("tools.kanban.repo_registry._load_registry", lambda path=None: reg)
    monkeypatch.setenv("TEST_REPO_TBM", str(repo))
    monkeypatch.setenv("TEST_REPO_COMPASS", str(tmp_path))
    monkeypatch.setenv("TEST_GITLAB_TOKEN", TOKEN)
    yield gl, repo, tmp_path
    srv.shutdown()


def _gh(repo, *args):
    return forge.run_pr_cli(["gh", "pr", *args], cwd=str(repo), capture_output=True, text=True, timeout=30)


def test_github_repos_are_untouched_passthrough(gitlab, monkeypatch):
    _gl, _repo, other = gitlab
    calls = []
    monkeypatch.setattr(subprocess, "run", lambda argv, **kw: calls.append((argv, kw)) or
                        subprocess.CompletedProcess(argv, 0, "[]", ""))
    out = forge.run_pr_cli(["gh", "pr", "list", "--state", "open"], cwd=str(other), capture_output=True, timeout=5)
    assert calls == [(["gh", "pr", "list", "--state", "open"], {"cwd": str(other), "capture_output": True,
                                                                  "timeout": 5})]
    assert out.stdout == "[]"
    assert forge.forge_config_for(other) is None and forge.forge_config_for(None) is None


def test_create_list_view_edit_close_in_gh_shape(gitlab):
    gl, repo, _ = gitlab
    created = _gh(repo, "create", "--title", "kanban: tbm-x", "--body", "b", "--head", "kanban/tbm-x",
                  "--base", "develop", "--draft")
    assert created.returncode == 0 and created.stdout.strip().endswith("/-/merge_requests/1")
    assert gl.mrs[1]["title"] == "Draft: kanban: tbm-x"                     # GitLab draft = title prefix
    listed = json.loads(_gh(repo, "list", "--head", "kanban/tbm-x", "--state", "open",
                            "--json", "url,number,headRefName,createdAt").stdout)
    assert listed == [{"url": created.stdout.strip(), "number": 1, "headRefName": "kanban/tbm-x",
                       "createdAt": "2026-11-29T10:00:01Z"}]
    for ref in (created.stdout.strip(), "1", "kanban/tbm-x"):                # url, number, branch
        view = json.loads(_gh(repo, "view", ref, "--json", "baseRefName,url").stdout)
        assert view["url"] == created.stdout.strip()
    assert _gh(repo, "view", "1", "--json", "url", "-q", ".url").stdout.strip() == created.stdout.strip()
    assert _gh(repo, "edit", "1", "--base", "main").returncode == 0 and gl.mrs[1]["target_branch"] == "main"
    assert _gh(repo, "close", "1", "--comment", "superseded").returncode == 0
    assert gl.mrs[1]["state"] == "closed" and gl.notes == ["superseded"]
    states = json.loads(_gh(repo, "list", "--head", "kanban/tbm-x", "--state", "all", "--json", "state").stdout)
    assert states == [{"state": "CLOSED"}]


def test_merged_mr_reads_as_merged(gitlab):
    gl, repo, _ = gitlab
    _gh(repo, "create", "--title", "t", "--body", "b", "--head", "kanban/tbm-y", "--base", "main")
    gl.mrs[1]["state"] = "merged"
    gl.mrs[1]["merged_at"] = "2026-11-29T11:00:00Z"
    out = json.loads(_gh(repo, "list", "--head", "kanban/tbm-y", "--state", "all", "--json", "state,mergedAt").stdout)
    assert out == [{"state": "MERGED", "mergedAt": "2026-11-29T11:00:00Z"}]
    assert forge.GitLabForge(forge.forge_config_for(repo)).pipeline_status("1") == "success"


def test_token_is_only_ever_a_header(gitlab, monkeypatch, caplog):
    gl, repo, _ = gitlab
    r = _gh(repo, "create", "--title", "t", "--body", "b", "--head", "kanban/tbm-z", "--base", "main")
    assert TOKEN not in " ".join(r.args) and TOKEN not in r.stdout + r.stderr
    assert set(gl.auth_seen) == {TOKEN}
    monkeypatch.setenv("TEST_GITLAB_TOKEN", "wrong-token-SYNTHETIC")
    bad = _gh(repo, "list", "--state", "open")
    assert bad.returncode == 1 and "HTTP 401" in bad.stderr and "wrong-token" not in bad.stderr
    assert TOKEN not in caplog.text


def test_unreachable_or_misconfigured_fails_open_with_exit_1(gitlab, monkeypatch):
    _gl, repo, _ = gitlab
    monkeypatch.delenv("TEST_GITLAB_TOKEN")
    r = _gh(repo, "list", "--state", "open")
    assert r.returncode == 1 and "unset" in r.stderr                      # same signal as gh failing
    monkeypatch.setenv("TEST_GITLAB_TOKEN", TOKEN)
    reg = forge.forge_config_for(repo)
    dead = {**reg, "gitlab_api": "http://127.0.0.1:9/api/v4"}
    monkeypatch.setattr(forge, "forge_config_for", lambda cwd: dead)
    r = _gh(repo, "list", "--state", "open")
    assert r.returncode == 1 and "unreachable" in r.stderr
    assert _gh(repo, "merge", "1").returncode == 1                        # no auto-merge on GitLab


def test_runner_pr_flow_helper_routes_through_the_forge(gitlab):
    from tools.genesis.reflexes import kanban as k

    gl, repo, _ = gitlab
    argv = ["gh", "pr", "create", "--title", "t", "--body", "b", "--head", "kanban/tbm-w", "--base", "main"]
    r = k._forge_pr_run(argv, cwd=str(repo), capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and gl.mrs[1]["source_branch"] == "kanban/tbm-w"


def test_registry_declares_the_tbm_gitlab_forge_without_a_secret():
    reg = yaml.safe_load((ROOT / "args" / "kanban_external_repos.yaml").read_text(encoding="utf-8"))
    tbm = reg["repos"]["icdev_tbm"]
    assert (tbm["forge"], tbm["gitlab_project"], tbm["token_env"]) == ("gitlab", PROJECT, "ICDEV_GITLAB_TOKEN_TBM")
    assert not any(k in tbm for k in ("token", "password", "private_token"))
    assert all(str(r.get("forge", "github")) == "github" for n, r in reg["repos"].items() if n != "icdev_tbm")
    # LAN HTTPS through a private CA, pinned for this repo only (it-gitlab-lan-tls)
    assert tbm["gitlab_api"].startswith("https://192.168.1.") and tbm["ca_file_env"] == "ICDEV_GITLAB_CA_TBM"


def _ca_cfg(tmp_path, **extra):
    ca = tmp_path / "ca.pem"
    ca.write_text(_SYNTH_CA, encoding="utf-8")
    return {"forge": "gitlab", "gitlab_api": "https://192.168.1.179:8944/api/v4", "gitlab_project": PROJECT,
            "token_env": "TEST_GITLAB_TOKEN", "ca_file_env": "TEST_GITLAB_CA", **extra}, ca


def test_private_ca_is_pinned_for_this_repo_only(tmp_path, monkeypatch):
    """With ca_file_env the forge passes an SSL context built from THAT CA to every request."""
    cfg, ca = _ca_cfg(tmp_path)
    monkeypatch.setenv("TEST_GITLAB_TOKEN", TOKEN)
    monkeypatch.setenv("TEST_GITLAB_CA", str(ca))
    seen = {}

    class Resp:
        def read(self):
            return b"[]"

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def opener(req, **kw):
        seen.update(kw)
        return Resp()

    f = forge.GitLabForge(cfg, opener=opener)
    assert f.list_mrs() == []
    import ssl as _ssl

    assert isinstance(seen.get("context"), _ssl.SSLContext)
    assert seen["context"].verify_mode == _ssl.CERT_REQUIRED and seen["context"].check_hostname
    assert len(seen["context"].get_ca_certs()) == 1                       # ONLY the private CA, no system store


def test_ca_misconfiguration_fails_closed(tmp_path, monkeypatch):
    cfg, ca = _ca_cfg(tmp_path)
    monkeypatch.setenv("TEST_GITLAB_TOKEN", TOKEN)
    monkeypatch.delenv("TEST_GITLAB_CA", raising=False)
    with pytest.raises(forge.ForgeError, match="CA env"):
        forge.GitLabForge(cfg, env={"TEST_GITLAB_TOKEN": TOKEN})
    with pytest.raises(forge.ForgeError, match="not found"):
        forge.GitLabForge(cfg, env={"TEST_GITLAB_TOKEN": TOKEN, "TEST_GITLAB_CA": str(tmp_path / "missing.pem")})
    with pytest.raises(forge.ForgeError, match="https"):
        forge.GitLabForge({**cfg, "gitlab_api": "http://127.0.0.1:8929/api/v4"},
                          env={"TEST_GITLAB_TOKEN": TOKEN, "TEST_GITLAB_CA": str(ca)})


def test_without_a_ca_no_context_is_passed(gitlab):
    _gl, repo, _ = gitlab
    reg = forge.forge_config_for(repo)
    seen = {}

    def opener(req, **kw):
        seen.update(kw)
        raise forge.urllib.error.URLError("stop")

    f = forge.GitLabForge({k: v for k, v in reg.items() if k not in ("ca_file_env", "ca_file")}, opener=opener)
    with pytest.raises(forge.ForgeError):
        f.list_mrs()
    assert "context" not in seen



# A SYNTHETIC self-signed CA certificate (test only; its key was discarded at generation).
_SYNTH_CA = """-----BEGIN CERTIFICATE-----
MIIDUTCCAjmgAwIBAgIUbSti4hv5d4IBV720E8MUZBRWRa4wDQYJKoZIhvcNAQEL
BQAwMDEuMCwGA1UEAwwlU1lOVEhFVElDIHRlc3QgQ0EgKGljZGV2IGZvcmdlIHRl
c3RzKTAeFw0yNjExMjkxODM2MDlaFw0zNjExMjYxODM2MDlaMDAxLjAsBgNVBAMM
JVNZTlRIRVRJQyB0ZXN0IENBIChpY2RldiBmb3JnZSB0ZXN0cykwggEiMA0GCSqG
SIb3DQEBAQUAA4IBDwAwggEKAoIBAQCyR4MxDJwpbeXG1XicRDsUbUgnfWvXo1+z
+LpcIt7XBLFP8fm5uyUkKcOy8vSJ5/d5H0WQZjv4SS14oDVFTy72fdWBH4YiJ1kv
m57yEpfHkPNyIug1wbSMYgDWmmZqri3bDe6/gIhgJKrJXip5w0Qa66M+Cge49Dvn
2u4W9Frs6b6qPyz1QCooa/+jCbdF31VMB0LgfSexiyptxCcxe2CAgeb6vHeljQVe
1fcMwvYRmcltt9XMv9XyNS8A4iUiZJekiAGFLN1F8iJHxgaBFxmiApV2FxXJugGc
kh5S7e2E92xeMUxK++3+Lp1ZMVkfmJTB6JdT+I67oaXEIEXKds3vAgMBAAGjYzBh
MB0GA1UdDgQWBBQKyK1JbKrNPIVpWx+q2796QDfHozAfBgNVHSMEGDAWgBQKyK1J
bKrNPIVpWx+q2796QDfHozAPBgNVHRMBAf8EBTADAQH/MA4GA1UdDwEB/wQEAwIB
BjANBgkqhkiG9w0BAQsFAAOCAQEApP7/Ph54ufWVmbeuBKVfhQwBWBN/MTYuzsJp
6KKvmkkoUz1/YDfazVKn+RX7xqDRn3o8lwsZDFXXHee6pyl/M62H2CTrrCTXFE8t
rJECDCnN8LI6Dewss2MvRIpsvzkvrARy08YSzFMgbU9sLtpwGk0ve8RGM9aEaQMC
QSeUPzwTuSjZJu0G2EozcCqGKtlFF0d2Yyhh1znBy63NByusomEHIGAS6yPwFL60
1PU7gycKC35whwZmRMzCmy3LpSOqE7iV/WbwTFc6LgBy7ywws+dMxEtvAWCBYtEF
KD3E6SFiBFNsXoNzG+eUDcBZ0kPfvOTG1QWFu+j8p7wRH0hv0Q==
-----END CERTIFICATE-----
"""
