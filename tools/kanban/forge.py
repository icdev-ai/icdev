# CUI // SP-CTI
"""Forge abstraction for the kanban runner's pull-request calls (it-gitlab-forge).

THE PROBLEM. Every PR call the runner makes is a `gh pr ...` subprocess, so an EXTERNAL repo hosted on a
GitLab forge (ICDEV[TBM]: the private GitLab CE on the operator's laptop) could be built and pushed but
never get a merge request, never be linked on the board, and every PR lookup for it read as "the forge
could not answer". docs/kanban/forge-gitlab.md maps each call and what it did for a non-GitHub origin.

THE SHAPE. One entry point, :func:`run_pr_cli`, called with the SAME argv the call site always built
(`["gh", "pr", ...]`) and the same subprocess keyword arguments:

  * a repo whose registry entry (args/kanban_external_repos.yaml) does not say ``forge: gitlab`` --
    ICDev itself and every existing external repo -- goes straight to ``subprocess.run`` with exactly
    those arguments. Nothing about the GitHub path changes;
  * a ``forge: gitlab`` repo is answered by :class:`GitLabForge` over the GitLab REST API (stdlib
    urllib), translated to the JSON shape `gh` prints, wrapped in a ``CompletedProcess`` -- so the
    call sites' existing parsing, error handling and FAIL-OPEN behaviour apply unchanged.

Supported for GitLab: ``pr list`` (--head, --state open|closed|merged|all, --json, --limit),
``pr view <url|number|branch>`` (--json, -q .field), ``pr create`` (--title --body --head --base
[--draft]: GitLab drafts are a "Draft: " title prefix), ``pr edit <ref> --base``, ``pr close <ref>
[--comment]``. Anything else returns exit 1 with a clear stderr -- the same signal as an unreachable
forge -- never an exception. There is deliberately NO ``pr merge``: a person merges in GitLab.

SECRETS. The token is read from the environment variable named by ``token_env`` (on Windows also from
the user environment, HKCU\\Environment, for a scheduler started before it was set). It is sent only in
the PRIVATE-TOKEN header and never appears in argv, stdout, stderr or logs.
"""
from __future__ import annotations

import json
import os
import re
import ssl
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional

GH_STATE = {"opened": "OPEN", "locked": "OPEN", "merged": "MERGED", "closed": "CLOSED"}
GL_STATE = {"open": "opened", "closed": "closed", "merged": "merged", "all": "all"}
_MR_URL = re.compile(r"/-/merge_requests/(\d+)")
TIMEOUT_S = 30


class ForgeError(RuntimeError):
    """A GitLab call failed. The message never contains the token."""


# ---------------------------------------------------------------- selection
def _user_env(name: str, env=None) -> str:
    env = os.environ if env is None else env
    v = (env.get(name) or "").strip()
    if v or os.name != "nt" or env is not os.environ:
        return v
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
            return str(winreg.QueryValueEx(k, name)[0]).strip()
    except OSError:
        return ""


def forge_config_for(cwd) -> Optional[Dict[str, Any]]:
    """The registry entry of the external repo rooted at *cwd* when it declares ``forge: gitlab``,
    else None (GitHub, the default). Never raises: a broken registry means GitHub, as today."""
    if cwd is None:
        return None
    try:
        from tools.kanban.repo_registry import _load_registry

        here = Path(str(cwd)).resolve()
        for name, cfg in ((_load_registry(None) or {}).get("repos") or {}).items():
            cfg = cfg or {}
            if str(cfg.get("forge") or "github").lower() != "gitlab":
                continue
            root = _user_env(cfg.get("root_env") or "") if cfg.get("root_env") else ""
            root = root or str(cfg.get("root") or "")
            if root and Path(root).expanduser().resolve() == here:
                return {"name": name, **cfg}
    except Exception:  # noqa: BLE001 -- selection must never break the runner
        return None
    return None


def run_pr_cli(argv: List[str], *, cwd=None, env=None, opener=None, **kwargs) -> subprocess.CompletedProcess:
    """Drop-in for ``subprocess.run(argv, cwd=cwd, **kwargs)`` at every runner `gh pr` call site."""
    cfg = forge_config_for(cwd) if argv and argv[0] == "gh" else None
    if cfg is None:
        return subprocess.run(argv, cwd=cwd, **kwargs)  # nosec B603 -- the call site's own fixed argv
    try:
        out = GitLabForge(cfg, env=env, opener=opener).gh(argv[1:])
        return subprocess.CompletedProcess(argv, 0, out, "")
    except ForgeError as exc:
        return subprocess.CompletedProcess(argv, 1, "", f"gitlab forge: {exc}")


# ---------------------------------------------------------------- GitLab
class GitLabForge:
    def __init__(self, cfg: Dict[str, Any], env=None, opener=None):
        api = _user_env(cfg["gitlab_api_env"], env) if cfg.get("gitlab_api_env") else ""
        self.api = (api or cfg.get("gitlab_api") or "").rstrip("/")
        self.project = cfg.get("gitlab_project") or ""
        token_env = cfg.get("token_env") or ""
        self._token = _user_env(token_env, env) if token_env else ""
        if not (self.api and self.project):
            raise ForgeError("registry entry needs gitlab_api (or gitlab_api_env) and gitlab_project")
        if not self._token:
            raise ForgeError(f"token env {token_env!r} is unset")
        if not (self.api.startswith("https://") or self.api.startswith("http://127.0.0.1")
                or self.api.startswith("http://localhost")):
            raise ForgeError("gitlab_api must be https or loopback")
        # A GitLab behind a PRIVATE certificate authority (e.g. the LAN HTTPS front of a laptop GitLab):
        # `ca_file_env` names an env var holding the CA bundle path. The SSL context then trusts ONLY that
        # CA, for this repo's calls only -- never the process-wide trust store, so GitHub calls are untouched.
        self._ctx = None
        ca_env = cfg.get("ca_file_env") or ""
        ca = _user_env(ca_env, env) if ca_env else (cfg.get("ca_file") or "")
        if ca_env and not ca:
            raise ForgeError(f"CA env {ca_env!r} is unset")
        if ca:
            if not Path(ca).is_file():
                raise ForgeError(f"CA file for {self.project} not found")
            if not self.api.startswith("https://"):
                raise ForgeError("a CA file only makes sense with an https gitlab_api")
            self._ctx = ssl.create_default_context(cafile=ca)
        self._open = opener or urllib.request.urlopen
        self._pid = urllib.parse.quote(self.project, safe="")

    # -- HTTP
    def _req(self, method: str, path: str, params: Optional[dict] = None, body: Optional[dict] = None):
        url = f"{self.api}/projects/{self._pid}{path}"
        if params:
            url += "?" + urllib.parse.urlencode(params)
        req = urllib.request.Request(url, method=method,
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={"PRIVATE-TOKEN": self._token, "Accept": "application/json",
                                              "Content-Type": "application/json", "User-Agent": "icdev-kanban"})
        try:
            kw: Dict[str, Any] = {"timeout": TIMEOUT_S}
            if self._ctx is not None:
                kw["context"] = self._ctx
            with self._open(req, **kw) as r:
                raw = r.read()
        except urllib.error.HTTPError as exc:
            raise ForgeError(f"HTTP {exc.code} on {method} {path}") from None
        except (urllib.error.URLError, OSError) as exc:
            raise ForgeError(f"unreachable ({type(exc).__name__}) on {method} {path}") from None
        return json.loads(raw or b"null")

    # -- model
    @staticmethod
    def as_gh(mr: dict) -> dict:
        title = mr.get("title") or ""
        return {"number": mr.get("iid"), "url": mr.get("web_url"), "headRefName": mr.get("source_branch"),
                "baseRefName": mr.get("target_branch"), "state": GH_STATE.get(mr.get("state"), "OPEN"),
                "createdAt": mr.get("created_at"), "mergedAt": mr.get("merged_at"), "title": title,
                "isDraft": bool(mr.get("draft") or mr.get("work_in_progress") or title.startswith("Draft:"))}

    def list_mrs(self, head: Optional[str] = None, state: str = "open", limit: int = 100) -> List[dict]:
        params: Dict[str, Any] = {"state": GL_STATE.get(state, "opened"), "per_page": min(max(limit, 1), 100),
                                  "order_by": "created_at", "sort": "desc"}
        if head:
            params["source_branch"] = head
        return [self.as_gh(m) for m in (self._req("GET", "/merge_requests", params) or [])][:limit]

    def resolve(self, ref: str) -> dict:
        ref = str(ref)
        m = _MR_URL.search(ref)
        if m or ref.isdigit():
            return self.as_gh(self._req("GET", f"/merge_requests/{m.group(1) if m else ref}"))
        found = self.list_mrs(head=ref, state="open") or self.list_mrs(head=ref, state="all")
        if not found:
            raise ForgeError(f"no merge request for {ref!r}")
        return found[0]

    def create(self, title: str, body: str, head: str, base: str, draft: bool) -> dict:
        t = title if not draft or title.startswith("Draft:") else f"Draft: {title}"
        return self.as_gh(self._req("POST", "/merge_requests", body={
            "source_branch": head, "target_branch": base, "title": t, "description": body,
            "remove_source_branch": False}))

    def pipeline_status(self, ref: str) -> Optional[str]:
        """The latest pipeline status for the MR (success, failed, running, ...), or None."""
        mr = self.resolve(ref)
        pls = self._req("GET", f"/merge_requests/{mr['number']}/pipelines") or []
        return pls[0].get("status") if pls else None

    # -- the gh subset the runner uses
    def gh(self, args: List[str]) -> str:
        if not args or args[0] != "pr" or len(args) < 2:
            raise ForgeError(f"unsupported on a gitlab forge: gh {' '.join(args[:2])}")
        sub, rest = args[1], args[2:]
        opts, pos = _parse(rest)
        if sub == "list":
            out = self.list_mrs(opts.get("--head"), opts.get("--state", "open"), int(opts.get("--limit", "30")))
            return json.dumps([_pick(p, opts.get("--json")) for p in out])
        if sub == "view":
            pr = self.resolve(pos[0] if pos else "")
            if opts.get("-q"):
                return str(pr.get(opts["-q"].lstrip("."), "") or "") + "\n"
            return json.dumps(_pick(pr, opts.get("--json")))
        if sub == "create":
            pr = self.create(opts.get("--title", ""), opts.get("--body", ""), opts.get("--head", ""),
                             opts.get("--base", "main"), "--draft" in opts)
            return (pr.get("url") or "") + "\n"
        if sub == "edit":
            pr = self.resolve(pos[0] if pos else "")
            if opts.get("--base"):
                self._req("PUT", f"/merge_requests/{pr['number']}", body={"target_branch": opts["--base"]})
            return ""
        if sub == "close":
            pr = self.resolve(pos[0] if pos else "")
            if opts.get("--comment"):
                self._req("POST", f"/merge_requests/{pr['number']}/notes", body={"body": opts["--comment"]})
            self._req("PUT", f"/merge_requests/{pr['number']}", body={"state_event": "close"})
            return ""
        raise ForgeError(f"unsupported on a gitlab forge: gh pr {sub}")


_FLAGS_WITH_VALUE = {"--head", "--state", "--json", "--limit", "--title", "--body", "--base", "-q", "--jq",
                     "--comment", "--search", "-R", "--repo"}


def _parse(rest: List[str]):
    opts: Dict[str, str] = {}
    pos: List[str] = []
    i = 0
    while i < len(rest):
        a = rest[i]
        if a in _FLAGS_WITH_VALUE and i + 1 < len(rest):
            opts["-q" if a == "--jq" else a] = rest[i + 1]
            i += 2
            continue
        if a.startswith("-"):
            opts[a] = "1"
        else:
            pos.append(a)
        i += 1
    return opts, pos


def _pick(pr: dict, fields: Optional[str]) -> dict:
    if not fields:
        return pr
    return {f: pr.get(f) for f in fields.split(",")}
