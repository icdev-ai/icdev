# Claude Code hook roles (T1-05)

Every hook wired in `.claude/settings.json` has exactly one role. A **gating** hook is
never wrapped in a shell neutraliser (`|| true`): its refusal is exit 2, and the wrapper
would turn it into an allow. An **advisory** hook may keep `|| true`, because it never
refuses anything: it exits 0 on every path it handles, so the wrapper only silences an
interpreter that cannot start (no `python` on PATH), which is the right outcome for a
context or logging hook. `session_start.py` states the same decision in its own docstring.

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
them gate is a decision: change its role here, REMOVE its `|| true`, give it a measured
exit-2 path, and survey its fire rate first (ground rule 4).

Survey before the change (2026-12-05), every hook run with its event's input and again with
malformed stdin, under both the project venv and the system `python` that Claude Code
actually invokes, and inside a scaffolded project with no `tools/`: every advisory run exited
0. So today the wrappers hide nothing but an interpreter that cannot start.

Enforced for this repository by `tests/hooks/test_hook_roles.py`.

Open question for the operator (not changed here): the scaffold template still wraps the
GATING PreToolUse hook in `|| true` (exa-bench-05-b, "the hook exits 1 on every call in a
scaffolded project"). Measured 2026-12-05 in a scaffold copy, it now loads and refuses a
`.env` read with exit 2, which the wrapper discards.
