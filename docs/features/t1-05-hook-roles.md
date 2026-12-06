# Claude Code hook roles (T1-05)

Every hook wired in `.claude/settings.json` has exactly one role. **None of them is wrapped
in `|| true`.** A shell neutraliser on a gating hook turns its refusal (exit 2) into an allow;
on an advisory hook it only hides a crash, which is the one thing an advisory hook should
make visible. A Python crash exits 1, which Claude Code shows as a non-blocking hook error,
so removing the wrapper from an advisory hook can never block a tool call.

| Hook | Event | Role | Why |
|---|---|---|---|
| `pre_tool_use.py` | PreToolUse | **gating** | Refuses a tool call with exit 2. The only control that sees a call inside a `--dangerously-skip-permissions` session. |
| `coordination.py` | PreToolUse, Stop, UserPromptSubmit | advisory | Soft leases and warnings between sessions; "must never block the agent". |
| `post_tool_use.py` | PostToolUse | advisory | Logs results and dispatches extension hooks; the tool has already run. |
| `notification.py` | Notification | advisory | Event logging. |
| `stop.py` | Stop | advisory | Session-end logging (and the opt-in `ICDEV_AUTO_COMMIT`, see T3-09). |
| `subagent_stop.py` | SubagentStop | advisory | Event logging. |
| `pre_compact.py` | PreCompact | advisory | Saves context before compaction; must never block compaction. |
| `user_prompt_submit.py` | UserPromptSubmit | advisory | Warn-only prompt screening; its exit-2 branch is commented out. |
| `session_start.py` | SessionStart | advisory | Prints the session context block. |

An advisory hook exits 0 on every path it handles, including malformed stdin. Making one of
them gate is a decision: change its role here, give it a measured exit-2 path, and survey its
fire rate first (ground rule 4).

Survey before the change (2026-12-05), every hook run with its event's input and again with
malformed stdin, under both the project venv and the system `python` that Claude Code
actually invokes: 22 of 22 advisory runs exited 0. Removing `|| true` therefore changes no
behaviour today; it only surfaces a future crash.

The scaffold template (`icdev/data/claude_bootstrap/claude/settings.json.template`) keeps its
wrappers on purpose for now (exa-bench-05-b: a scaffolded project ships no `tools/`, so the
hooks cannot load there). Enforced for this repository by `tests/hooks/test_hook_roles.py`.
