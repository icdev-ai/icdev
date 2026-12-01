# CUI // SP-CTI
"""Close the runner's loop for a GitLab-hosted external repo (it-gitlab-loop).

`pr_watcher` owns the ``pr_opened -> done`` edge, but it only ever sees a task through a GitHub
``/pull/N`` URL (``list_pr_tasks``), and ``pr_linker`` lists only the repo the process stands in.
A card built in an external repo whose registry entry says ``forge: gitlab`` therefore had no
executor_url and was never checked again. Measured 2026-11-30: icdev_tbm card ``tbm-ing-01`` sat
in ``pr_opened`` with its MR !2 merged while the watcher logged ``checked=0`` every cycle.

This settles exactly those cards, conservatively:

* only tasks in ``pr_opened`` whose repo resolves to an external root with a GitLab forge
  (GitHub repos and ICDev's own tasks are left to pr_watcher, byte-unchanged);
* the MR is found by its exact head branch ``kanban/<task_id>`` in every state;
* an empty executor_url is filled with the MR URL (never overwritten, as pr_linker);
* a MERGED MR moves the card to ``done`` through the watcher's own status writer, which keeps
  its refusal to complete a manual gate; a CLOSED-unmerged MR is only reported;
* nothing is merged here, and a forge failure is recorded, never raised.

GitLab URLs never match the watcher's GitHub pattern, so the watcher's CI / merge / sibling
logic never acts on a GitLab MR: that stays the operator's (or GitLab's) job.
"""
from __future__ import annotations

from typing import Any, Callable, Dict, Iterable, List, Optional

from tools.logging.icdev_logger import get_logger

logger = get_logger(__name__)

STATUSES = ("pr_opened",)


def _pick(mrs: List[dict]) -> Optional[dict]:
    """Merged beats open beats closed: a merged MR on the branch is the landing, whatever is newer."""
    for state in ("MERGED", "OPEN", "CLOSED"):
        for m in mrs:
            if (m.get("state") or "").upper() == state:
                return m
    return None


def settle_gitlab_tasks(
    *,
    list_tasks: Callable[[], Iterable[dict]],
    resolve_repo: Callable[[str], Any],
    forge_config: Callable[[str], Optional[dict]],
    forge_factory: Callable[[dict], Any],
    link: Callable[[str, str], bool],
    set_status: Callable[[str, str, str], bool],
    dry_run: bool = False,
) -> Dict[str, Any]:
    out: Dict[str, Any] = {"checked": 0, "linked": [], "done": [], "refused": [], "open": [],
                           "closed_unmerged": [], "no_mr": [], "errors": [], "dry_run": dry_run}
    forges: Dict[str, Any] = {}
    for task in list_tasks():
        task_id = task.get("id")
        if not task_id:
            continue
        try:
            target = resolve_repo(task_id)
            if not getattr(target, "is_external", False) or not getattr(target, "root", None):
                continue
            root = str(target.root)
            cfg = forge_config(root)
            if not cfg:
                continue
            out["checked"] += 1
            if root not in forges:
                forges[root] = forge_factory(cfg)
            mr = _pick(forges[root].list_mrs(head=f"kanban/{task_id}", state="all", limit=20) or [])
            if mr is None:
                out["no_mr"].append(task_id)
                continue
            state, url, number = (mr.get("state") or "").upper(), mr.get("url") or "", mr.get("number")
            if state == "CLOSED":
                out["closed_unmerged"].append(task_id)
                continue
            if url and not (task.get("executor_url") or "").strip():
                if dry_run or link(task_id, url):
                    out["linked"].append(task_id)
            if state == "OPEN":
                out["open"].append(task_id)
                continue
            reason = f"gitlab MR !{number} merged ({url})"
            if dry_run or set_status(task_id, "done", reason):
                out["done"].append(task_id)
            else:
                out["refused"].append(task_id)
        except Exception as exc:  # noqa: BLE001 -- one repo failing never stops the poll
            out["errors"].append({"task_id": task_id, "error": f"{type(exc).__name__}: {exc}"[:300]})
    return out


def settle_from_watcher(get_conn, dry_run: bool = False) -> Dict[str, Any]:
    """The production wiring, called once per pr_watcher poll."""
    from tools.ci.pr_watcher import _set_task_status
    from tools.kanban.forge import GitLabForge, forge_config_for
    from tools.kanban.pr_linker import link_if_unlinked
    from tools.kanban.repo_registry import resolve_task_repo

    def list_tasks() -> List[dict]:
        conn = get_conn()
        try:
            rows = conn.execute(
                "SELECT id, executor_url FROM kanban_tasks WHERE status IN (%s)" % ",".join(["%s"] * len(STATUSES)),  # nosec B608 -- placeholders only
                STATUSES,
            ).fetchall()
            return [{"id": r["id"], "executor_url": r["executor_url"]} for r in rows]
        finally:
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass

    def link(task_id: str, url: str) -> bool:
        conn = get_conn()
        try:
            ok = link_if_unlinked(conn, task_id, url)
            conn.commit()
            return ok
        finally:
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass

    res = settle_gitlab_tasks(
        list_tasks=list_tasks,
        resolve_repo=resolve_task_repo,
        forge_config=forge_config_for,
        forge_factory=GitLabForge,
        link=link,
        set_status=lambda tid, status, reason: _set_task_status(get_conn, tid, status, reason),
        dry_run=dry_run,
    )
    if res["done"] or res["linked"] or res["errors"] or res["refused"]:
        logger.info("gitlab settle: done=%s linked=%s refused=%s errors=%d",
                    res["done"], res["linked"], res["refused"], len(res["errors"]))
    return res
