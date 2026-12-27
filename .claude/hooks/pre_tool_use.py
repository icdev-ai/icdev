# [TEMPLATE: CUI // SP-CTI]
# ICDEV™ Pre-Tool-Use Hook — Safety validation before tool execution
# Adapted from ADW pre_tool_use.py

"""
Pre-tool-use hook that validates tool calls before execution.

Blocks:
    - Dangerous rm -rf commands
    - Destructive git commands (reset --hard, clean -f, push --force, ...)
    - Access to .env files containing secrets
    - UPDATE/DELETE/DROP/TRUNCATE on every append-only table (D6, NIST AU)
      See APPEND_ONLY_TABLES list in is_append_only_table_modification()
    - Direct sqlite3.connect() that bypasses the storage layer
    - Writes/deletes forbidden by the D-ORCH-8 file access tiers
    - Deletion of a remote branch that still holds unmerged commits
    - `git worktree add` outside the sanctioned roots
    - A raw `gh pr merge` on a KANBAN-LINKED PR — the sanctioned door
      (`cli.py --set-status <id> done --merge`) runs thirteen gates the raw
      command runs none of. An UNLINKED PR is still allowed.
and self-greens staged changes with review_loop before a `git commit`.

This file is the Claude Code ENTRY POINT, not the implementation. Every check
lives in ``tools/hooks/shared_checks.py``, which ``tools/airgap/hook_compat.py``
— the guard every non-Claude-Code orchestrator calls — imports too, so the two
paths cannot drift apart (hgx-guard-01). What still lives here is DATA: the
canonical APPEND_ONLY_TABLES list, which CLAUDE.md's guardrail, the child-app
generator and coherence_checker's autofix all read from this file.

Scaffolded projects (exa-bench-10)
----------------------------------
This same file is packaged and copied into every project `icdev init` creates,
and such a project has NO ``tools/`` tree — so resolving the implementation as
``<root>/tools/hooks/shared_checks.py`` raised ``FileNotFoundError`` on every
tool call there, silenced by the ``|| true`` in the generated settings.json.
``shared_checks.py`` therefore ships BESIDE this file (see PAYLOAD_MODULES) and
is looked up in both places.

What a scaffolded project gets is the DOCUMENTED SUBSET, not the full set: the
checks whose dependency is this file, stdlib, git or ``args/`` all run; the
three that need ICDEV's own ``tools/`` modules cannot and are named as inert by
:func:`payload_status` rather than being silently skipped. Rationale and the
options considered: docs/features/exa-bench-10-packaged-hook-payload.md.
Run ``python .claude/hooks/pre_tool_use.py --self-test`` to see which is which.

Exit codes:
    0 = allow tool call
    2 = block tool call (shows error to Claude)

Enforcement (exa-bench-05)
--------------------------
Exit 2 only means anything if the shell that runs this hook propagates it.
``.claude/settings.json`` wired it as ``python … pre_tool_use.py || true`` from
the beginning, which made every refusal below advisory: the hook printed
``BLOCKED: …`` and the tool call ran anyway. Because
``tools/agents/adapters/claude_cli.py`` launches Claude Code with
``--dangerously-skip-permissions`` (D394), this hook is the ONLY thing that
observes a tool call inside a spawned session — so nothing did.

The wrapper is gone, and so is the global ``ICDEV_PRETOOLUSE_ENFORCE=0``
switch that replaced it (item 5): there is no way to stand the whole hook down.

``ICDEV_<CHECK>_GUARD=0``
    Skip ONE check -- honoured only with ``ICDEV_GUARD_OVERRIDE_REASON`` and an
    unexpired ``ICDEV_GUARD_OVERRIDE_EXPIRES`` (YYYY-MM-DD), logged on every use
    (``tools.hooks.shared_checks.guard_override_active``). See
    :data:`CHECK_KILL_SWITCHES`.

The ``|| true`` was redundant for its apparent purpose anyway: :func:`main`
already exited 0 on ``json.JSONDecodeError`` and on any unexpected exception, so
a broken hook failed open without shell help. What the wrapper actually
suppressed was the working case.

Internal errors (T1-06)
-----------------------
A broken guard no longer reads as an allow. Malformed hook input, an exception
in any check, and an implementation that cannot be loaded all go through
:func:`_internal_error`, which appends a record to
``.tmp/pretooluse_internal_errors.jsonl`` and then, by
``ICDEV_PRETOOLUSE_FAIL_MODE``:

``enforce``
    refuses the call (exit 2) and says why.
``report`` (default until the survey is done)
    prints ``WOULD HAVE DENIED`` and allows the call (exit 0). The log is the
    survey: how often the guard breaks, and on what.
"""

import importlib.util
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

# rls-bypass: repo root resolved from __file__, never os.getcwd() — this hook
# runs from whichever worktree invoked it, so cwd is not the repository root.
REPO_ROOT = Path(__file__).resolve().parents[2]
HOOK_DIR = Path(__file__).resolve().parent

#: T1-06. ``enforce`` denies a call when the guard itself fails; ``report``
#: (default) records the failure and allows it, so the rate can be measured first.
FAIL_MODE_ENV = "ICDEV_PRETOOLUSE_FAIL_MODE"
INTERNAL_ERROR_LOG = REPO_ROOT / ".tmp" / "pretooluse_internal_errors.jsonl"
#: Item 4 (report-only phase for the scaffold template's ``|| true``): every
#: refusal this hook decides is appended here BEFORE it exits 2. In a project made
#: by ``icdev init`` the template still wraps the hook in ``|| true``, so the exit
#: status is discarded; this log is the record of what WOULD have been blocked,
#: and the survey that decides whether the wrapper can go reads it.
REFUSAL_LOG = REPO_ROOT / ".tmp" / "pretooluse_refusals.jsonl"
_REFUSAL_EXCERPT = 240


def _record_refusal(check: str, tool_name: str, tool_input, reason: str) -> None:
    """Append one refusal record. A write failure is reported, never fatal: the
    refusal itself must not depend on the log."""
    import hashlib

    raw = json.dumps(tool_input, sort_keys=True, default=str)
    record = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "check": check,
        "tool_name": tool_name,
        "reason": reason.splitlines()[0][:300] if reason else "",
        "input_sha256": hashlib.sha256(raw.encode("utf-8")).hexdigest(),
        "input_excerpt": raw[:_REFUSAL_EXCERPT],
    }
    try:
        REFUSAL_LOG.parent.mkdir(parents=True, exist_ok=True)
        with open(REFUSAL_LOG, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(record) + "\n")
    except OSError as exc:
        print(f"pre_tool_use: could not record refusal: {exc}", file=sys.stderr)


def _internal_error(reason: str, tool_name: str = "") -> None:
    """The guard could not decide. Record it, then deny (enforce) or allow (report).

    Always exits. Writing the record must never be the reason a call is allowed,
    so a write failure is reported on stderr and the decision still follows the
    mode.
    """
    mode = "enforce" if os.environ.get(FAIL_MODE_ENV, "report").strip().lower() == "enforce" else "report"
    record = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "mode": mode,
        "tool_name": tool_name,
        "reason": reason[:2000],
    }
    try:
        INTERNAL_ERROR_LOG.parent.mkdir(parents=True, exist_ok=True)
        with open(INTERNAL_ERROR_LOG, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(record) + "\n")
    except OSError as exc:
        print(f"pre_tool_use: could not record internal error: {exc}", file=sys.stderr)
    if mode == "enforce":
        print(
            f"BLOCKED: the pre_tool_use guard failed internally, so this call is "
            f"refused rather than allowed unchecked: {reason}",
            file=sys.stderr,
        )
        sys.exit(2)
    print(
        f"WOULD HAVE DENIED ({FAIL_MODE_ENV}=report): the pre_tool_use guard "
        f"failed internally: {reason}",
        file=sys.stderr,
    )
    sys.exit(0)

def _guard_unloadable(reason: str) -> None:
    """R30f: the guard could not LOAD its own checks. Deny in EVERY fail-mode.

    Distinct from ``_internal_error`` (T1-06), where a check that RAISES while
    deciding is recorded and, in ``report`` mode, allowed so the rate can be
    measured. A guard that cannot load is not a guard at all: this is how every
    generated child app ran open (tools/hooks shipped empty, the hook could not
    load shared_checks.py, and report mode allowed every call). Recorded, then
    exit 2, whatever ICDEV_PRETOOLUSE_FAIL_MODE says.
    """
    record = {"ts": datetime.now(timezone.utc).isoformat(), "mode": "load_failure",
              "tool_name": "", "reason": reason[:2000]}
    try:
        INTERNAL_ERROR_LOG.parent.mkdir(parents=True, exist_ok=True)
        with open(INTERNAL_ERROR_LOG, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(record) + "\n")
    except OSError as exc:
        print(f"pre_tool_use: could not record load failure: {exc}", file=sys.stderr)
    print(
        "BLOCKED: the pre_tool_use guard could not load its own checks, so every call is "
        f"refused until it can (restore tools/hooks or re-run prebuild_bootstrap): {reason}",
        file=sys.stderr,
    )
    sys.exit(2)

#: Implementation modules this hook loads by path — and therefore the modules
#: `icdev init` MUST ship beside it, or the hook cannot load at all.
#: ``tools/installer/prebuild_bootstrap.py`` packages each one into
#: ``icdev/data/claude_bootstrap/claude/hooks/``, and
#: ``coherence_checker.py::check_bootstrap_parity`` reads THIS tuple out of the
#: packaged hook to prove each named module actually shipped with it.
PAYLOAD_MODULES = ("shared_checks.py",)


def _payload_module_candidates(filename: str) -> tuple:
    """Where *filename* may live, most authoritative first.

    ``tools/hooks/`` is the canonical copy in THIS repo and stays first so a
    checkout always runs the tree's own code. A project scaffolded by
    `icdev init` has no ``tools/`` tree, so the packaged copy beside this hook
    is the one that resolves there.
    """
    return (REPO_ROOT / "tools" / "hooks" / filename, HOOK_DIR / filename)


def _load_payload_module(filename: str):
    """Load one PAYLOAD_MODULES entry by file path.

    By path rather than ``from tools.hooks import shared_checks`` because
    importing the ``tools`` package executes its compatibility shim, which pulls
    in ``icdev.tools.llm.router`` (~90ms measured). This hook runs before EVERY
    tool call, so that cost would land on every one of them.

    Deliberately not wrapped in try/except: a guard that cannot load must fail
    loudly, not silently stop guarding. It names both candidates it tried,
    because the failure that hid here for a whole release looked like a bare
    ``FileNotFoundError`` on a path nobody expected the hook to want.
    """
    for candidate in _payload_module_candidates(filename):
        if candidate.is_file():
            spec = importlib.util.spec_from_file_location(
                f"icdev_hook_{Path(filename).stem}", candidate
            )
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            return module
    tried = "\n  ".join(str(c) for c in _payload_module_candidates(filename))
    raise FileNotFoundError(
        f"pre_tool_use hook cannot load its implementation '{filename}'. "
        f"Tried:\n  {tried}\n"
        "In this repo it lives in tools/hooks/; in a project scaffolded by "
        "`icdev init` it ships beside this hook. Re-run "
        "`python tools/installer/prebuild_bootstrap.py` if the packaged copy "
        "is missing."
    )


# Every check below is implemented once, in shared_checks, so this hook and
# tools/airgap/hook_compat.py (the headless path) cannot drift apart again.
#: Every name this hook reads off shared_checks. Checked at load, inside the try:
#: a module that loads but lacks one is a guard that cannot run, not a call to
#: allow (R30f follow-up: a missing bound name exited 1, a missing call-time one
#: went through the report-mode handler -- both let the call through).
_REQUIRED_SHARED_CHECKS = (
    "is_dangerous_rm_command", "is_env_file_access", "is_direct_sqlite_usage", "_matches_tier",
    "worktree_add_target", "remote_branch_delete_targets", "is_append_only_table_modification",
    "check_file_access_tiers", "check_review_loop_precommit", "check_worktree_path",
    "check_write_outside_worktree", "check_branch_deletion", "check_git_danger",
    "check_default_branch_push", "check_gh_pr_merge_bypass", "check_network_egress",
    "check_agent_rules", "guard_override_active", "ENV_FILE_BLOCK_REASON", "DANGEROUS_RM_BLOCK_REASON",
    "APPEND_ONLY_BLOCK_REASON", "DIRECT_SQLITE_BLOCK_REASON",
)

try:
    shared_checks = _load_payload_module(PAYLOAD_MODULES[0])
    _missing = [n for n in _REQUIRED_SHARED_CHECKS if not hasattr(shared_checks, n)]
    if _missing:
        raise AttributeError(f"{PAYLOAD_MODULES[0]} lacks {', '.join(_missing)}")
    is_dangerous_rm_command = shared_checks.is_dangerous_rm_command
    is_env_file_access = shared_checks.is_env_file_access
    is_direct_sqlite_usage = shared_checks.is_direct_sqlite_usage
    _matches_tier = shared_checks._matches_tier
    _worktree_add_target = shared_checks.worktree_add_target
    _remote_branch_delete_targets = shared_checks.remote_branch_delete_targets
except Exception as _payload_exc:
    if __name__ == "__main__":
        # Run as the hook: an unloadable guard must not exit 1, which Claude
        # Code treats as a non-blocking error and lets the call through (T1-06)
        # -- and, R30f, must not be allowed in report mode either: deny.
        _guard_unloadable(f"{type(_payload_exc).__name__}: {_payload_exc}")
    raise


def is_append_only_table_modification(tool_name: str, tool_input: dict) -> bool:
    """Block UPDATE/DELETE/DROP/TRUNCATE on all append-only tables (NIST 800-53 AU, D6).

    This list must stay in sync with init_icdev_db.py. Run the governance
    validator to detect drift: python tools/testing/claude_dir_validator.py --json
    """
    APPEND_ONLY_TABLES = [
        "web_fetch_provenance",   # oss-cite-01: a fetch is an observation; re-fetch appends
        "idc_sop_authorship",     # R2f-2: who created/edited an infra SOP; the two-person rule reads it
        "bdc_sop_authorship",  # R15-2: who created/edited a boundary SOP; the two-person rule reads it
        "mc_sop_authorship",  # R15-2: who created/edited a migration SOP; the two-person rule reads it
        "odc_sop_authorship",  # R15-2: who created/edited a observability SOP; the two-person rule reads it
        "sdc_sop_authorship",  # R15-2: who created/edited a security SOP; the two-person rule reads it
        "cpmp_tbm_feed_snapshots",  # tbm-contract-feed: ICDEV[TBM] EVM/funds as imported; a new feed appends
        # cch-obs-07, migration 20260827235301. One row per LLM call the response
        # cache avoided. It exists because every savings figure was previously
        # derived live `FROM llm_response_cache`, so a saving died with the row
        # that caused it -- and rows die routinely (ttl_seconds, LRU eviction,
        # invalidate()). A cache is ALLOWED to forget; the record of what it saved
        # is not. An UPDATE here would rewrite what a call cost at the one moment
        # that cost was knowable, and the avoided calls cannot be re-derived
        # because they already did not happen. A correction is a new row.
        "llm_cache_savings_ledger",
        # rmf-vis-01, migration 20260902223458. One row per (fabric,
        # measurement) of what the discovery stack could SEE at a moment.
        # An RMF/cATO package's coverage history IS this series, and it is not
        # re-derivable -- re-running the measurement tomorrow answers a
        # different question. An UPDATE here would rewrite what visibility was
        # on the day an assessor asked, which is the one moment it mattered.
        # A correction is a new snapshot.
        "asset_visibility_snapshots",
        # === CHILD-INHERITABLE (copied to child apps via step_09c) ===
        # Core audit
        "audit_trail",
        # Where the audit_trail hash chain starts (exa-audit-03, migration
        # 20260812041301). It states that rows below a given id predate the
        # chain writer and are unverifiable rather than tampered. Moving that
        # boundary is precisely how you would launder a removed row back into
        # "it never had a hash anyway", so a re-cutover appends a second row and
        # the earliest one still wins.
        "audit_chain_genesis",
        # kpr-watch-02, migration 20260819011454. One row per OBSERVED
        # TRANSITION of a PR's merge eligibility. It is the only record of WHEN
        # a PR became mergeable, so it is the only thing the "this should have
        # merged 40 minutes ago" alarm can measure an age against — and an
        # observation that a PR was eligible at 03:14 does not stop being true
        # when it merges at 03:15. An UPDATE here would not correct the past, it
        # would move the clock the alarm reads, which is indistinguishable from
        # switching the alarm off for that PR.
        "pr_merge_eligibility_events",
        # Refinement-cycle snapshots of the supplemental harness state
        # (exa-refine-05, migration 20260812074403). A snapshot is a
        # point-in-time record of what the harness looked like before it
        # rewrote itself; editing one rewrites the state a rollback claims to
        # return to, which is the one thing that must not be forgeable. A
        # rollback therefore appends a pre_rollback snapshot rather than
        # touching the original.
        "supplemental_state_snapshots",
        # The applied refinements inside a cycle, same table pair. "This cycle
        # was rolled back" is an appended ('cycle','rolled_back') row, never a
        # status flip — cycle_status() derives the verdict at read time.
        "supplemental_refinements",
        "hook_events",
        # Approval-gate verdicts for irreversible agent actions (ars-appr-01,
        # migration 342). A decision has no lifecycle: someone authorised an
        # irreversible action once, for a stated reason. An UPDATE here rewrites
        # who is answerable for a force-push that already happened, so a
        # correction is a new row.
        "agent_approval_log",
        # Detection findings from the agent rule engine (agov-det-05, migration
        # 20260809201320). A finding is an OBSERVATION — at this time, this rule
        # matched these events — and an observation has no lifecycle. Editing
        # one rewrites what the platform saw, after a reviewer may already have
        # acted on it, so a re-evaluation appends instead. Mutable triage state,
        # if it is ever wanted, belongs in a separate table keyed on finding_id.
        "agent_findings",
        # Governance twin observations (icx-cnf-03, migration 20261114163435). An
        # observation is the evidence a twin read and the digest of the verdict it
        # gave; replay re-judges it later. An edited row would replay to whatever
        # it was edited into, so a new reading appends a new row.
        "twin_governance_observations",
        # Cortex canvas governance/facade audit (ctx-canvas-01)
        "cortex_audit",
        # Constitutional AI per-rule critique trail (agx-verify-02, migration 292, NIST AU)
        "constitutional_audit_log",
        # Reproduce-or-drop replay evidence (oss-poc-01, migration 295, NIST AU).
        # Every replay of a dynamic finding, ever — this is what makes a
        # "confirmed" finding auditable and what proves a reproduction
        # discriminates. dynamic_findings itself is mutable (status transitions)
        # and is deliberately NOT listed here.
        "finding_replay_attempts",
        # BOM Evidence Engine (migration 322).
        # bom_match_decisions holds a human's reconciliation verdicts, keyed on a
        # pair of line hashes. Clusters are a projection recomputed OVER these on
        # every run — the decisions are the ONLY durable record of what a person
        # actually approved. Edit one and you have silently rewritten a judgement
        # the customer's budget was signed off against.
        "bom_match_decisions",
        "bom_audit",
        # Phase-E V&V hardening (migration 025) — append-only status transition log
        "kanban_status_transitions",
        # FORGE Academy XP provenance (aca-int-07, migration 315). An award is an
        # event: corrections are new compensating rows, never an UPDATE, or the
        # ledger stops being evidence for the certificates that cite it.
        "fa_xp_ledger",
        # What a certificate was issued against (aca-int-07, migration 317).
        # Revoking a certificate means recording a revocation, not deleting
        # the evidence that it was once issued.
        "fa_certificate_evidence",
        # Who assigned what, and who overrode which grade (aca-trn-04,
        # migration 323). An override that can be edited afterwards is not an
        # audit trail — correcting one means recording the correction.
        "fa_instructor_audit",
        # Assessment attempt ledger (aca-trn-01, migration 324). An attempt limit
        # whose ledger can be UPDATEd away is not a limit, and fa_xp_ledger cites
        # these rows as the provenance of an award. An instructor forgiving a
        # learner's attempts appends a kind='reset' row; it never DELETEs the
        # attempts it forgives, and attempts_used() counts forward from that marker.
        # The one in-place write is closed_at/score flipping NULL -> set exactly
        # once when a served attempt is graded (assessment._close_attempt, guarded
        # by "WHERE closed_at IS NULL") — the intended lifecycle of a row rather
        # than a rewrite of history, the same exception ad_password_reset_tokens
        # carries below.
        "fa_step_attempts",
        # FathomDesk auto-trading (append-only NIST AU)
        "ad_trade_audit",
        "ad_kill_switch",
        "ad_decision_snapshots",
        # FathomDesk news (plan adn-)
        "ad_news_items",
        "ad_news_scenario_links",
        "ad_news_clusters",
        "ad_news_patterns",
        # FathomDesk macro regime classification store (migration 021, NIST AU — append-only signal log)
        "ad_macro_regimes",
        # FathomDesk Trading Oracle (append-only predictions + convergence)
        "ad_trading_predictions",
        "ad_trading_convergence_events",
        "ad_trading_decision_approvals",
        # FathomDesk user-defined alerts (append-only fired-alert log)
        "ad_alerts_log",
        # FathomDesk auth — password-reset audit (used_at flips, never DELETE before purge)
        "ad_password_reset_tokens",
        # FathomDesk auth — MFA attempts audit (NIST AU; required for rate-limit forensics)
        "ad_mfa_attempts",
        # FathomDesk BYOK — credential audit (NIST AU; tracks every set/delete/test/used)
        "ad_credential_audit",
        # FathomDesk tenancy — invitations are append-only (revoked_at + accepted_at flips, never DELETE)
        "ad_tenant_invitations",
        # FathomDesk billing (Phase 5B) — Stripe webhook audit (NIST AU; idempotency + forensics)
        "ad_stripe_events",
        # FathomDesk progression (Phase 6.1) — XP events audit (NIST AU; idempotency + anti-farming audit)
        "ad_xp_events",
        # FathomDesk progression (Phase 6.2) — earned badges (NIST AU; badges never un-award)
        "ad_user_achievements",
        # FathomDesk challenges (Phase 6.3.5) — sandbox order fills (NIST AU; full trade audit)
        "ad_sandbox_orders",
        # FathomDesk challenges (Phase 6.3.5 follow-up) — daily snapshots drive continuously-held predicate; rewriting history would corrupt past-day checks
        "ad_sandbox_daily_snapshots",
        # FathomDesk tax-lots (Phase 7+) — realizations are tax history; must be append-only
        "ad_tax_realizations",
        # FathomDesk tax-lots (Phase 7+) — wash-sale flags audit; must be append-only
        "ad_tax_wash_sale_flags",
        # FathomDesk options coach (Phase 7.6) — event history; recommendation column mutable, rows never deleted
        "ad_options_coach_events",
        # FathomDesk lessons (Phase 6.5) — quiz attempt audit (NIST AU; anti-cheat + learning analytics)
        "ad_user_quiz_attempts",
        # AI-ify Canvas (penta-aiify-04) — PRD provenance/citation lineage for
        # AI-boosted PRDs; the latest row per phase supersedes, never mutated
        "aiify_prd_provenance",
        # Document Modernization Engine (docmod, migration 258) — findings state
        # transitions are superseding rows; scan runs and catalog curation are audit
        "docmod_findings",
        "docmod_scan_runs",
        "docmod_catalog_audit",
        # Document Modernization — semantic claim tracking (dmx-claims-02, migration
        # 283). Claim status transitions are superseding rows (supersedes_id chain);
        # a state change is a NEW row, never a mutation. HITL + deterministic-first.
        "dic_claims",
        # Phase 44 — Innovation Adaptation
        "extension_execution_log",
        "memory_consolidation_log",
        # Phase 29 — Proactive Monitoring
        "auto_resolution_log",
        # Phase 36 — Evolutionary Intelligence
        "propagation_log",
        # Phase 37 — AI Security
        "prompt_injection_log",
        "ai_telemetry",
        "ai_telemetry_chain_genesis",  # aia-rec-02: the telemetry hash chain's genesis
        "ai_mission_measurements",  # aia-eval-01: mission-metric measurement ledger
        "ai_system_suspensions",  # aia-act-01: per-AI-system suspend/resume ledger
        "ai_risk_acceptances",  # aia-act-02: time-boxed AI risk acceptance ledger
        "ai_owner_notifications",  # aia-act-03: owner-notification sent-log (dedupe state)
        # Phase 22 — Marketplace
        "marketplace_reviews",
        "marketplace_scan_results",
        # Phase 69 — OpenClaw Bridge
        "openclaw_exports",
        # Multi-Agent Orchestration
        "agent_vetoes",
        # Dashboard Auth (D169-D172)
        "dashboard_auth_log",
        # Phase 24 — DevSecOps
        "devsecops_pipeline_audit",
        # Phase 28 — Remote Gateway
        "remote_command_log",
        # Phase 35 — Innovation Engine (D206)
        "innovation_signals",
        "innovation_triage_log",
        # ACF normalized innovation engine outputs (append-only)
        "innovation_signal",
        # Phase 39 — Observability
        "agent_executions",
        # Phase 40 — NLQ
        "nlq_queries",
        # Phase 22 — Marketplace (immutable published versions)
        "marketplace_versions",
        # Phase 34 — Dev Profiles (immutable rows, D183)
        "dev_profiles",
        # Phase 45 — OWASP Agentic AI Security (D258, D259, D260)
        "tool_chain_events",
        "agent_trust_scores",
        "agent_output_violations",
        # Agentic AI safety_layer SIEM event sink (append-only, best-effort forwarder)
        "siem_events",
        # Phase 46 — Observability, Traceability & XAI (D280-D290)
        "otel_spans",
        "prov_entities",
        "prov_activities",
        "prov_relations",
        "shap_attributions",
        # xai_assessments is NOT append-only (svc-fu-24): it is a BaseAssessor table
        # (D289) holding the CURRENT per-requirement state, upserted in place on
        # every assess() like the other 20 *_assessments tables. The immutable
        # record of each run is its xai_assessed audit_trail row.
        # crx-db-03 — Retention framework action log (append-only NIST AU record of every prune/archive)
        "retention_action_log",
        # sag-cron-01 — User-facing cron run log (append-only record of every scheduled job execution)
        "agent_cron_runs",
        # Phase 47 — Production Readiness Audit (D292)
        "production_audits",
        # Phase 47 — Production Remediation (D296-D300)
        "remediation_audit_log",
        # OSCAL Ecosystem (D306 — validation audit trail)
        "oscal_validation_log",
        # Phase 48 — AI Transparency & Accountability (D307-D315)
        "confabulation_checks",
        "fairness_assessments",
        "model_cards",
        "system_cards",
        "ai_use_case_inventory",
        # Phase 49 — AI Accountability (D316-D321)
        "ai_oversight_plans",
        "ai_accountability_appeals",
        "ai_incident_log",
        "ai_ethics_reviews",
        # Phase 52 — Code Intelligence (D332)
        "code_quality_metrics",
        "runtime_feedback",
        # Phase 53 — OWASP ASI + FedRAMP 20x (D339)
        "owasp_asi_assessments",
        # Phase 57 — EU AI Act (D349)
        "eu_ai_act_assessments",
        # Phase 64 — RAG Subsystem (D-RAG-8, D-RAG-11)
        "rag_ingestion_log",
        "rag_retrieval_log",
        # RAG provenance ledger — append-only AIA chain-of-custody (D-AIDP, NIST AU-3)
        "rag_provenance_ledger",
        # HITL trust deltas (trust-hitl-01, migration 20260815063941). What a
        # human actually approved when they overrode a TRUST gate: the before and
        # after text, claim-anchored, with the findings on each side. That is
        # EVIDENCE — this text became that text at this moment — and editing it
        # rewrites what a reviewer was shown after they signed off on it. A
        # correction appends a successor pointing at its predecessor through
        # supersedes_delta_id, the same rule sbom_records follows. The reviewer's
        # DISPOSITION is mutable state and lives in approval_items, which is
        # deliberately NOT in this list.
        "trust_deltas",
        # The agent event log (hcx-evt-01, migration 20260816122036). One row per
        # model-visible event — turn_start, request_context, assistant_message,
        # tool_call, tool_result, turn_end — carrying the payload's SHA-256
        # always and the payload itself only when the classification policy in
        # args/agent_event_log.yaml allows. It exists because
        # agent_loop_sessions.messages_json is UPSERT-overwritten every turn, so
        # turn N stops existing the moment turn N+1 is written; an event log that
        # could be edited would restore exactly that defect. A correction is a
        # new event. tools/agent_runtime/event_log.py exposes append(),
        # read_session() and next_seq() and no mutating verb at all.
        "agent_session_events",
        # ICDEV Cortex governance audit — one append-only row per governed Cortex
        # call (ctx-govern-03, NIST AU). cortex_sessions is intentionally NOT here
        # (mutable session lifecycle: status/updated_at).
        "cortex_audit",
        # Where the cortex_audit hash chain starts (icx-cnf-06, migration
        # 20261114175314): the count and digest of the rows written before it.
        # Editing it would let a changed pre-chain row verify again.
        "cortex_audit_chain_genesis",
        # Phase 69 — Codebase Assistant (D-CA-6)
        "codebase_qa_cache",
        # Genesis v2.0 (D-GEN-6, D-GEN-10)
        "genesis_audit",
        # Genesis reflex observer (monitoring — append-only NIST AU)
        "reflex_observations",
        # Knowledge Graph (D-KARL-1)
        "kg_retrieval_log",
        # Phase 64 Extension — Fine-Tuning (D-FT-3, D-FT-9, D-FT-14, D-FT-16, D-FT-13)
        "ft_dataset_examples",
        # RAG-to-FT Pipeline (D-KARL-5, D-KARL-8)
        "ft_pipeline_runs",
        "ft_quality_snapshots",
        "ft_training_job_events",
        "ft_evaluations",
        "ft_promotion_log",
        "ft_hyperparam_results",
        # Trajectory-to-Training Pipeline (D-FT-TRAJ)
        "ft_trajectory_steps",
        # === PARENT-ONLY (excluded from child apps — D-CHILD-3) ===
        # Proposal Lifecycle (D-PROP-3 — reviews, findings, status history are immutable)
        "proposal_reviews",
        "proposal_review_findings",
        "proposal_status_history",
        # Creative Engine (D357 — creative_competitors excluded: allows UPDATE for status transitions)
        "creative_signals",
        "creative_pain_points",
        "creative_feature_gaps",
        "creative_specs",
        "creative_trends",
        # ACF normalized creative engine inputs (append-only)
        "creative_gap",
        # GovCon Intelligence (Phase 59, D361-D373)
        "sam_gov_quota_events",
        "rfp_shall_statements",
        "rfp_requirement_patterns",
        "icdev_capability_map",
        "proposal_section_drafts",
        "govcon_awards",
        # Customer Delivery Tracking (D374)
        "customer_deliveries",
        # Phase 59 — Questions to Government (D-QTG-2)
        "proposal_question_responses",
        # Phase 60 — CPMP (D-CPMP-7)
        "cpmp_status_history",
        "cpmp_negative_events",
        "cpmp_evm_periods",
        "cpmp_cdrl_generations",
        "cpmp_cor_access_log",
        # RFI Workbench (migration 236) — export log is append-only
        "rfi_workbench_exports",
        # RFI Capability-Gap Demand Loop (migration 251) — provenance links are
        # immutable (gap -> emitted kanban task). rfi_capability_gaps itself is NOT
        # append-only (frequency/priority update in place).
        "rfi_gap_task_links",
        # Phase 61 — ANVIL Critique (Feature 3)
        "anvil_critique_sessions",
        "anvil_critique_findings",
        # Phase 61 — Prompt Chain Execution (Feature 2)
        "prompt_chain_executions",
        # Phase 61 — Dispatcher Mode (Feature 1)
        "dispatcher_mode_overrides",
        # Phase 63 — Industry Research Engine (D-RES-5)
        # research_sessions excluded: allows UPDATE for status transitions
        # research_verticals excluded: allows UPDATE for activation
        "research_signals",
        "research_challenges",
        "research_regulatory_map",
        "research_build_buy",
        "research_dossiers",
        "research_trends",
        "research_capability_map",
        "research_forecasts",
        # Proposal Genesis (D-PG-1 through D-PG-10)
        "pg_proposal_genesis_audit",
        "pg_amendment_diffs",
        "pg_pulse_proposal_links",
        "pg_proposal_quality_scores",
        "pg_bid_decisions",
        "pg_bid_decision_outcomes",
        "pg_win_loss_records",
        "pg_win_loss_lessons",
        "pg_crm_interactions",
        "pg_crm_engagement_scores",
        "pg_capture_activities",
        "pg_capture_gate_decisions",
        "pg_teaming_assessments",
        "pg_pwin_assessments",
        # Proposal Genesis Enhancement (append-only review/theme/experiment tracking)
        "pg_review_findings",
        "pg_theme_tracking",
        "pg_quality_experiments",
        # File Sync Module (D-SYNC-7 — sync_log is append-only, NIST AU)
        "sync_log",
        # Phase 65 — Quality Design Canvas (D-QDC-5)
        "qdc_audit",
        "qdc_gate_results",
        "qdc_uqs_history",
        # Phase 65 — Adaptive Intelligence (Red Team, Convergence, Stagnation, Benchmarks)
        "red_team_results",
        "genesis_convergence_log",
        "genesis_stagnation_log",
        "agent_benchmark_results",
        # GSD-adapted: 4-Level Verification, Context Pressure, Deviation Rules (D-GSD-1 through D-GSD-9)
        "stub_detection_results",
        "context_pressure_events",
        "deviation_rule_events",
        # Evolution Daemon (D-EVO-1, Phase 36 autonomous lifecycle)
        "evolution_audit",
        # Outcome Verifier (D-EVO-6, self-healing feedback loop)
        "outcome_verification_log",
        # SOAR-lite response playbooks (crx-sec-02) — append-only per-run event log (NIST AU)
        "soar_playbook_audit",
        # NemoClaw-Adapted Agent Sandboxing (D-NC-1, D-NC-2, D-NC-3, D-NC-5)
        "credential_broker_log",
        "egress_policy_audit",
        "blueprint_digests",
        "propagation_verifications",
        # Bayesian Teaching Intelligence Layer (D-BT-1 through D-BT-6)
        "bayesian_teaching_scores",
        # Phase 66 — Workflow Discipline Engine (D-WF-1 through D-WF-7)
        "workflow_reconciliations",
        "workflow_handoffs",
        # WriteGuard (D-WG-9 — analysis results/findings are immutable)
        "wg_analysis_results",
        "wg_analysis_findings",
        # DataBridge (D-DB-6 — sync log, mapping log, messages are append-only)
        "db_sync_log",
        "db_mapping_log",
        "db_messages",
        # Connector Forge (D-CF sandbox/promotion logs are append-only)
        "db_forge_sandbox_log",
        "db_forge_promotions",
        # CloudForge (D-CF-10, D-CF-15, D-CF-20, D-CF-21 — all append-only)
        "cf_provision_log",
        "cf_siem_events",
        "cf_runbook_executions",
        "cf_runbook_task_log",
        # Phase 67 — Engineering Review Board (D-RB-2, D-RB-10 — audit + findings + remediation append-only)
        "review_board_audit",
        "review_board_findings",
        "review_board_remediation_log",
        "review_board_health_history",
        # Phase 68 — Autonomy Engine (D-AE-5, D-AE-10, D-AE-12 — observations, actions, behavior append-only)
        "autonomy_observations",
        "autonomy_actions",
        "autonomy_behavior_log",
        # Phase 67 — Bayesian Autoresearch (D-AR-4)
        "experiment_results",
        "bayesian_experiment_scores",
        # Scout Daemon (D-SCT-1 — daily autonomous scan audit trail)
        "scout_audit",
        # Phase 70 — AIOps/LLMOps Adaptation (append-only audit/event tables)
        "llm_gateway_audit",
        "prompt_audit_log",
        "llm_cost_alerts",
        "model_drift_events",
        "sre_slo_measurements",
        "sre_runbook_executions",
        "sre_incident_events",
        "agent_topology_snapshots",
        # Phase 71 — Sandbox Executor (D-SEC-10)
        "sandbox_execution_log",
        # Phase 71 — CRAG Evaluation (D-RAG-23)
        "rag_evaluation_campaigns",
        "rag_evaluation_results",
        # Phase 70 — Redaction & Data Protection (D-RDT-1)
        "redaction_audit",
        # Phase 72 — Notification Gateway (Hermes adaptation)
        "notification_log",
        # Phase 72 — ICDEV™ Studio (D364, D365 — case history + automation runs)
        "studio_case_history",
        "studio_automation_runs",
        # DWO / dwo-evt-01 — trigger evaluation audit ("why did this run start")
        "studio_trigger_events",
        # DWO / dwo-mcp-02-d5 — every MCP dispatch attempt (allowed, refused,
        # pending approval), with the actor and the gate's decision
        "studio_mcp_dispatch_audit",
        # Cross-canvas KG build audit log (append-only — NIST AU)
        "canvas_kg_build_log",
        # Phase 73 — Findings + Oracle Predictions (NIST AU, append-only)
        "finding_approvals",
        "oracle_convergence_events",
        "oracle_predictions",
        "oracle_remediation_proposals",
        # Phase 4 (Internal Awareness) — Q&A messages are append-only (NIST AU)
        "icdev_qa_messages",
        # Awareness run log + health snapshots (NIST AU, append-only)
        "awareness_run_log",
        "awareness_component_health",
        # IDP per-component scorecard history (idp-score-03, migration
        # 20260802222900). A trend line you can UPDATE is not a trend line —
        # a wrong point is corrected by recording a new one, never by editing
        # the old one, or "is this component getting better" stops being
        # answerable from the data.
        "idp_scorecard_history",
        # IDP rule-level scorecard exemptions (idp-score-04, migration
        # 20260803030514). The log IS the record: an exemption is an authority
        # claim, and the only thing that makes one reviewable later is knowing
        # who approved it and why. An UPDATE would overwrite the approver and a
        # DELETE would erase the fact that anyone waived anything, so every
        # state change — request, approval, denial, revocation — appends.
        "idp_rule_exemptions",
        # Observability Canvas integration (D-OC audit trail, NIST AU)
        "od_audit",
        "nc_audit",
        "ndc_audit",  # R35: the network canvas audit (blueprint_helpers._audit)
        # ODC Twin — MITRE ATT&CK coverage events (migration 028, append-only NIST AU)
        "mitre_coverage",
        # Passive CVE Watcher — ATO continuous monitoring (NIST SI-4, CA-7)
        "cve_passive_watch_log",
        # BDC cATO Twin — compliance control snapshots (migration 027, NIST AU)
        "compliance_snapshots",
        # SDC Attack Path Twin — append-only attack graph (NIST AU; migration 028)
        "attack_graph_nodes",
        "attack_graph_edges",
        # Network Canvas simulation history (migration 037, NIST AU)
        "nc_simulation_sessions",
        "nc_simulation_runs",
        "nc_simulation_artifacts",
        # Cross-canvas event bus (migration 037, NIST AU — payload history preserved)
        "canvas_events",
        # ODC MITRE ATT&CK technique catalog (migration cvo-odc-01, append-only NIST AU)
        "odc_mitre_techniques",
        # Security Framework (Phase 74 — sec-fnd)
        "security_policies",
        "user_compartments",
        "security_context_log",
        "abac_decisions",
        "mac_violations",
        "rls_audit",
        "column_mask_audit",
        "field_filter_audit",
        # FathomDesk Market Breadth (migration 047 — periodic breadth snapshots, NIST AU)
        "ad_breadth_snapshots",
        # FathomDesk Value Compass (migration 048 — F&G + Buffett snapshots, NIST AU)
        "ad_fear_greed_snapshots",
        "ad_buffett_snapshots",
        # Strategos interdiction analysis results (migration 058, NIST AU — append-only ranked outputs)
        "sg_interdiction_results",
        # Strategos Analyst Annotation Layer (migration 060, NIST AU — append-only annotation store)
        "sg_analyst_annotations",
        # DES execution audit log (NIST AU — append-only)
        "des_execution_events",
        # Strategos SOCMINT signals (migration 023, NIST AU — append-only ingestion log)
        "sg_socmint_signals",
        # FathomDesk analyst panel decision audit (migration 078, SEC Rule 17a-4 / NIST AU)
        "ad_decision_audit",
        # FathomDesk backtest result store (migration 057, NIST AU — append-only)
        "ad_backtest_runs",
        # HITL Workflow Management (migration 079, NIST AU — feedback, submissions, citations append-only)
        "wf_feedback",
        "wf_document_submissions",
        "wf_citations",
        # icx-cnf-02, migration 20261114162849: the ledger of declared decision
        # steps (proposed / decided / spent / withdrawn) and a person's ruling on a
        # Cortex finding. A decision is a new row, never an edit.
        "wf_decision_steps",
        "cortex_finding_adjudications",
        # icx-coe-01, migration 20261117231010: the engineering standards register's
        # lifecycle ledger (seeded / proposed / reviewed / adopted / deprecated),
        # hash-chained per standard. A standard's status is the replay of its rows.
        "coe_standard_events",
        # icx-coe-02, migration 20261118010237: the ADR records' lifecycle ledger
        # (seeded / proposed / accepted / returned / superseded / deprecated), hash-chained
        # per ADR. idp_rule_exemptions (above) gained its triggers in the same migration.
        "coe_adr_events",
        # icx-coe-03, migration 20261118024513: the conformance bundle ledger (prepared, then a
        # person publishes or refuses), hash-chained per repo. Only a published bundle leaves.
        "coe_conformance_events",
        # osx-cap-02, migration 20261118113000: the data discovery export ledger (a source's
        # icos-discovery/v1 bundle prepared, then a person publishes or refuses), hash-chained.
        "data_discovery_export_events",
        # osx-cop-02, migration 20261118140000: the AI-BOM export ledger (the factory's own
        # icos-aibom/v1 bundle prepared, then a person publishes or refuses), hash-chained.
        "aibom_export_events",
        # osx-cop-05, migration 20261118143737: the FOCUS cost bundle ledger (prepared, then a
        # person publishes or refuses), hash-chained per billing month. Only a published bundle leaves.
        "finops_focus_events",
        # icx-ent-01, migration 20261118231119: the AI-assisted vulnerability discovery ledger
        # (targets, runs, measurements, patch proposals, findings bundles), hash-chained per stream.
        "vr_events",
        # icx-ent-02, migration 20261119040000: the objective-evidence ledger (a system's report
        # prepared, then a person of its org publishes or refuses), hash-chained per system.
        "ec_events",
        # icx-ent-03, migration 20261122003636: the signed factory build ledger (a target's build
        # prepared and signed by the factory's key, then a person of its org publishes or refuses).
        "fb_events",
        # icx-coe-04, migration 20261118070149: the golden path ledger (seeded, proposed,
        # drift-checked, then a person publishes, refuses or retires), hash-chained per path.
        "coe_golden_path_events",
        # icx-cop-01, migration 20261118104743: the FORGE Academy CoP ledger (mission attempts on each
        # learner's chain; xAPI batches prepared, then a person publishes or refuses) and the
        # learners' pseudonyms, kept once.
        "cop_academy_events",
        "cop_academy_learners",
        # icx-ent-04, migration 20261122112221: the store publisher ledger (a store package prepared
        # and its card signed by the publisher's key, then a person of its org publishes or refuses).
        "sp_events",
        # WNE artifact store (migration 084, NIST AU — append-only)
        "wne_artifacts",
        # Genesis reflex output artifact store (migration 188, NIST AU — append-only reflex output log)
        "genesis_outputs",
        # Genesis design phase-transition log (migration 189, NIST AU — append-only phase audit)
        "genesis_phase_log",
        # Genesis reflex run log (migration 116, NIST AU — cooldown tracking + audit)
        "genesis_reflex_log",
        # NMCE — AI conversation audit trail (migration canvas, NIST AU)
        "mc_net_ai_sessions",
        # Migration Canvas — forced wave-close HITL override audit (crx-mig-01, NIST AU — append-only)
        "mc_wave_close_overrides",
        # STRATEGOS — war readiness event log (migration 118, NIST AU — append-only I&W audit)
        "sg_war_readiness_events",
        # STRATEGOS — adversarial data validation audit (NIST AU-9 — append-only)
        "sg_adversarial_validation_audit",
        # STRATEGOS — INTSUM grounding force-override audit (migration 280, nav-strat-01, NIST AU — append-only HITL override log)
        "sg_intsum_grounding_audit",
        # STRATEGOS — OPORD grounding force-override audit (migration 279, NIST AU — append-only)
        "sg_opord_grounding_audit",
        # NDC↔Migration — topology snapshots (NIST AU; phase-completion history must be immutable)
        "nc_topology_snapshots",
        # Phase 71 — OHC Ops Hub Canvas (migration 120, NIST AU — adapter health log + drift events append-only)
        "ohc_adapter_health_log",
        "ohc_data_drift_events",
        # GovLift DoD IL4 Cloud Migration (NIST AU — audit log append-only)
        "govlift_audit_log",
        # AI Traceability (migration 121 — cross-canvas AI decision audit log, NIST AU-2/AU-3)
        "canvas_ai_decisions",
        # Cross-Agency Data Transfer (NIST AU-2, AU-9 — append-only transfer audit log)
        "cross_agency_transfers",
        # IL5 data ingestion audit (NIST AU-2, AU-12 — 30-second SLA display pipeline)
        "il5_ingestion_log",
        # Canvas Instances — seeding audit (NIST AU — append-only activation log)
        "canvas_instances",
        # Migration Design Canvas — audit trail (NIST AU, append-only)
        "mc_audit",
        # NOC Operations Canvas — audit trail (NIST AU, append-only)
        "noc_audit",
        # Peering Management Canvas — audit trail (NIST AU, append-only)
        "pmc_audit",
        # Circuit & Capacity Canvas — audit trail (NIST AU, append-only)
        "ccc_audit",
        # DDoS & Security Ops Canvas — audit trail (NIST AU, append-only)
        "dsoc_audit",
        # OSINT Privacy Sanitizer — PII detection/redaction audit (NIST AU, migration 159)
        "osint_privacy_audit",
        # AI Augmentation Canvas — scan sessions and audit trail (NIST AU, append-only)
        "aac_scans",
        "aac_audit_log",
        # ISP/Telco — Partner & Agreement Lifecycle (NIST AU, append-only amendment log)
        "nc_agreement_amendments",
        # ISP/Telco — Cross-Connect Order Workflow (NIST AU, append-only order state log)
        "ccc_xc_order_events",
        # DoD/IC Access Control Audit (Phase 163 — G-02/G-05, NIST AU-2/AU-12)
        "canvas_access_grants",
        "user_mfa",
        "mfa_attempts",
        "gateway_rate_limits",
        # DoD/IC PKI + Continuous Auth (G-05/G-11/G-14, NIST AU-2/AU-12/IA-11)
        "abac_audit",
        "session_risk_log",
        # AI Data Mapping — transformation artifact audit (NIST AU-9, append-only)
        "dd_mapping_transforms",
        # Data Design Canvas (dcpr-) — audit trails + immutable run-logs (NIST AU-9, append-only)
        # dd_audit / dm_audit are trigger-protected; the run/scan logs are insert-only.
        # EXCLUDED: dd_lineage (runtime DELETE of edges), ddc_runbook_executions (runtime status UPDATE + DELETE).
        "dd_audit",
        "dm_audit",
        "dm_policy_audit_log",
        "dm_csp_sync_log",
        "dm_contract_test_runs",
        "dd_query_history",
        "dd_anomaly_runs",
        "dd_quality_runs",
        "dd_pii_scans",
        # Slide Deck Generator — generation audit trail (NIST AU, append-only)
        "slides_audit",
        # ACE (Autonomous Collaborative Engine) — step execution audit trail + skill candidates (NIST AU, append-only)
        "ace_audit_log",
        "databridge_agent_access_log",
        "ace_step_audit_log",
        "ace_webhook_log",
        "ace_skill_candidates",
        # icx-ace-01, migration 20261115114944: the ACE auto-dispatch grants log
        # (granted / revoked / suspended / expired / stop_all / resume_all).
        "ace_dispatch_grants",
        # SIPA Software Integrity & Provenance Assessor (sipa-, NIST AU — assessment evidence is immutable)
        "integrity_capabilities",
        "integrity_findings",
        "integrity_verdicts",
        "integrity_authorizations",
        # ACF Autonomous Capability Foundry (acf-, append-only signal/concept/spec/ledger)
        "foundry_runs",
        "foundry_signals",
        "foundry_specs",
        "foundry_tasks_emitted",
        "foundry_outcomes",
        # Co-Workers canvas — session links are immutable evidence (NIST AU)
        "cwk_sessions",
        # EQO Centralized Logging (eqo-log-01, migration 181) — log rows are immutable evidence (NIST AU)
        "centralized_logs",
        # Enterprise-configurable platform (Phase 5) — component enable/profile/override audit
        "component_audit_log",
        # MCIP DAT — DTI snapshots are append-only audit trail (NIST AU-9, issue-18)
        "mcip_dti_scores",
        # SBX (sbx-sig-02, migration 20260808053058) — SBOM 2026 minimum-elements
        # conformance scores, including for SBOMs received from vendors. A past score
        # is the basis of a past acceptance decision, so re-scoring appends (NIST AU-9).
        "sbom_conformance_assessments",
        # ECR SSO — session records are append-only NIST AU (sso_providers is mutable)
        "sso_sessions",
        # ECR SOC 2 — evidence records are immutable compliance evidence (NIST AU-9, migration 211)
        "evidence_items",
        # ECR DRES — zone assignments are append-only audit trail (NIST AU-9, migration 212)
        "tenant_zone_assignments",
        # ECR DRES-03 — GDPR erasure audit log (append-only NIST AU, immutable evidence of erasure)
        "erasure_audit",
        # ECR Billing (migration 213) — usage events are immutable billing audit records (NIST AU-9)
        "usage_events",
        # ECR API Keys (migration 215) — keys are append-only; revocation sets revoked_at, never deletes (NIST AU-9)
        "api_keys",
        # IDR — conflict resolution trail is append-only (resolution recorded in-place, rows never deleted — NIST AU)
        "idr_conflicts",
        # IDR — TRUST publish-gate override audit (migration 276 — NIST AU): one row per force_* override
        "idr_publish_audit",
        # Pulse — judge-verdict publish-gate override audit (migration 281 — NIST AU): one row per admin force_publish
        "pulse_publish_audit",
        # NQE / Forward Networks Integration (migration 220, 222 — NIST AU)
        "nc_advisory_assessments",   # impact assessment results — proof chain for ATO
        "nc_nqe_audit_log",          # every translate/run/approve action traced
        "nc_remediation_status_log", # every status transition for remediation actions
        "nc_poam_items",             # formal POAM entries (FedRAMP/DoD format)
        "nc_poam_status_log",        # POAM milestone/status change log
        "nc_exceptions",             # filed exceptions for unmitigated vulnerabilities
        "nc_exception_approvals",    # AO/ISSO/ISSM approval chain for exceptions
        # PVM — Predictive Vulnerability Management (migration 221)
        "nc_vuln_predictions",       # time-series risk scores per CVE (NIST AU)
        "nc_patch_plans",            # AI-generated patch schedules (immutable once created)
        # PNA — Predictive Network Analytics (migration 222)
        "nc_eol_predictions",        # device end-of-life/support risk scores
        "nc_bgp_predictions",        # BGP session instability forecasts
        "nc_compliance_drift",       # STIG/compliance baseline drift predictions
        "nc_capacity_predictions",   # bandwidth saturation forecasts
        "nc_change_risk",            # pre-change failure probability scores
        "nc_supply_chain_risk",      # vendor supply-chain risk aggregation
        # TimesFM Forecasting microservice (migration 219) — forecast audit log append-only NIST AU
        "forecast_audit",
        # ACE QA Agent (NIST AU — test evidence is immutable)
        "ace_qa_runs",
        "ace_qa_failures",
        # BI Dashboard Canvas — AI chart-generation audit trail (NIST AU)
        "bi_generation_log",
        # prop-sec-05 — Aggregation Guard / mosaic-effect rule evaluation log (NIST AU)
        "aggregation_events",
        # Document Modernization Engine (docmod-core, migration 257) — scan runs and
        # findings are append-only (state transitions = new row w/ supersedes_id);
        # catalog curation audit is NIST AU append-only
        "docmod_scan_runs",
        "docmod_findings",
        "docmod_catalog_audit",
        # Pipeline Design Canvas (pdx-sec-04, NIST AU) — write-route audit trail and
        # twin/snapshot history are immutable evidence; rows never UPDATE/DELETE
        # pdc_snapshots deliberately excluded (pdx reconciliation, user-approved
        # 2026-07-18): design-history working store with bounded auto-snapshot
        # retention (review finding P1-7), not an audit record.
        "pc_audit",
        "pipeline_snapshots",
        # Security Design Canvas (migration 272, NIST AU) — sc_audit carries DB-level
        # immutability triggers (sc_audit_no_update/no_delete); non-repudiation trail
        # for ZIG capability/activity/evidence/assessment writes (cnr-zig-03)
        "sc_audit",
        # AI Strategy Canvas audit trail (NIST AU-9) — DB-level immutability on
        # both backends: SQLite RAISE(ABORT) triggers in tools/aisg/db/init_db.py,
        # PostgreSQL aisg_audit_no_update/no_delete via init_db + migration
        # 20261008003850_aisg_audit_pg_immutability.
        "aisg_audit",
        # LPX LLM-proxy virtual-key lifecycle (lpx-keys-03, NIST AU) — issuance,
        # rotation, revocation, and expiry are immutable evidence; rows never
        # UPDATE/DELETE.
        "llm_proxy_key_audit",
        # AI GameDay per-team API-call receipts (lpx-teams-03) — spend attribution
        # for competition integrity; append-only in fact (only engine.log_api_receipt
        # inserts, every other reference is a SELECT). Rows never UPDATE/DELETE.
        "ttx_api_log",
        # AI GameDay League (gdx-aud-01, migration 136, NIST AU) — of the 8 gd_ai_*
        # tables only these three are append-only IN FACT. Every write site was
        # audited; each of the three has INSERT-only call sites and no upsert:
        #   gd_ai_artifacts      — db.py::save_artifact (INSERT ... RETURNING)
        #   gd_ai_llmops_events  — db.py::log_llmops_event (INSERT)
        #   gd_ai_training_pairs — db.py::save_training_pair, nova_hook.py
        #                          ::_persist_to_ft_datasets (both plain INSERT)
        # The other five are MUTABLE BY DESIGN and are deliberately NOT listed —
        # registering them would break the league:
        #   gd_ai_tournaments — db.py::update_tournament UPDATEs status/current_round
        #   gd_ai_teams       — db.py::update_team_scores UPDATEs cumulative deltas
        #   gd_ai_rounds      — db.py::update_round UPDATEs status/started/completed
        #   gd_ai_judge_evals — db.py::save_judge_eval ON CONFLICT DO UPDATE (re-judge)
        #   gd_ai_leaderboard — db.py::upsert_leaderboard ON CONFLICT DO UPDATE
        #                       (a recomputed snapshot, not an audit record)
        # Kept in sync with the migration 136 docstring by
        # tests/test_gdx_gameday_append_only.py.
        "gd_ai_artifacts",
        "gd_ai_llmops_events",
        "gd_ai_training_pairs",
    ]
    # NOTE: runtime_invocations (migration 341) is deliberately NOT listed. It
    # is telemetry with a genuine lifecycle — the recorder opens a row 'running'
    # and UPDATEs it closed with duration and status — so it is not append-only
    # and claiming otherwise here would both misdescribe it and block legitimate
    # repair. Audit EVIDENCE belongs above; operational telemetry does not.

    return shared_checks.is_append_only_table_modification(
        tool_name, tool_input, APPEND_ONLY_TABLES
    )


def check_file_access_tiers(tool_name: str, tool_input: dict) -> str:
    """Check file access tiers. Returns error message if blocked, None if allowed.

    Decision D-ORCH-8: Tiered file access control.
    """
    return shared_checks.check_file_access_tiers(
        tool_name, tool_input, repo_root=REPO_ROOT
    )


def run_review_loop_precommit(tool_name: str, tool_input: dict) -> str:
    """Self-green staged changes with review_loop before a `git commit`.

    Warn-only by default (the commit proceeds). Set ICDEV_REVIEW_LOOP_BLOCK=1 to
    hard-block a non-green commit, or ICDEV_REVIEW_LOOP_PRECOMMIT=0 to disable.
    """
    return shared_checks.check_review_loop_precommit(
        tool_name, tool_input, repo_root=REPO_ROOT,
        notify=lambda message: print(message, file=sys.stderr),
    ) or ""


def check_worktree_path(tool_name: str, tool_input: dict) -> str:
    """Refuse a ``git worktree add`` outside the sanctioned roots.

    Blocks rather than warns — a check is what makes a convention hold. Set
    ICDEV_WORKTREE_GUARD=0 to disable. Fails OPEN on any resolution error.
    """
    return shared_checks.check_worktree_path(
        tool_name, tool_input, repo_root=REPO_ROOT
    ) or ""


def check_write_outside_worktree(tool_name: str, tool_input: dict) -> str:
    """Refuse a write whose resolved target is outside the session worktree.

    The boundary D-ORCH-8's glob tiers cannot express (exa-bench-07). REPO_ROOT
    is resolved from ``__file__``, so in a worktree it IS the worktree — which is
    the right anchor here: ``AgentSession.working_dir`` is what ``claude_cli``
    hands the child as cwd, and that is a worktree, not the main checkout.

    Set ICDEV_WRITE_BOUNDARY_GUARD=0 to disable or =monitor to record without
    refusing. Fails OPEN on any resolution error.
    """
    return shared_checks.check_write_outside_worktree(
        tool_name, tool_input, repo_root=REPO_ROOT
    ) or ""


def check_branch_deletion(tool_name: str, tool_input: dict) -> str:
    """Refuse to delete a remote branch that still holds unmerged commits.

    Deleting a head branch CLOSES its pull request as closed-not-merged, and
    `gh pr reopen` cannot undo it once the ref is gone. Set
    ICDEV_BRANCH_DELETE_GUARD=0 to disable. Fails OPEN on any error.
    """
    return shared_checks.check_branch_deletion(
        tool_name, tool_input, repo_root=REPO_ROOT
    ) or ""


def check_git_danger(tool_name: str, tool_input: dict) -> str:
    """Refuse a destructive git command (OPT-51).

    Wired into ``main()`` by exa-bench-06. The patterns have lived in
    shared_checks since hgx-guard-02, but only the HEADLESS path called the
    check — so ``git reset --hard origin/main`` and ``git clean -fdx`` were
    refused by ``hook_compat.run_pre_tool_check`` and ALLOWED here. That is the
    wrong way round: this is the path a session running with
    ``--dangerously-skip-permissions`` depends on (D394).
    """
    return shared_checks.check_git_danger(tool_name, tool_input) or ""


def check_default_branch_push(tool_name: str, tool_input: dict, cwd: str = "") -> str:
    """Refuse a ``git push`` to the repository's DEFAULT branch (omx-guard-08).

    *cwd* is the hook payload's ``cwd`` -- the directory the session's shell is
    in, which is the repository being pushed, not this hook's REPO_ROOT. Set
    ICDEV_DEFAULT_BRANCH_PUSH_GUARD=0 to disable. Fails OPEN on any error.
    """
    return shared_checks.check_default_branch_push(
        tool_name, tool_input, cwd=cwd or None
    ) or ""


def check_gh_pr_merge_bypass(tool_name: str, tool_input: dict) -> str:
    """Refuse a raw ``gh pr merge`` on a kanban-linked PR (kpr-rvfy-05).

    The sanctioned door — ``tools/kanban/cli.py --set-status <id> done --merge``
    through ``tools/kanban/land.py`` — runs thirteen checks and writes ``done``
    only after the forge CONFIRMS the merge. A raw ``gh pr merge`` runs none of
    them, and on 2026-08-29 twelve PRs were landed that way.

    Branch protection is not the alternative here: it is unavailable on the
    private user-owned repo (403), and it accepts a repo where no check ever
    reported, which is exactly the 2026-08-29 dead-runner case the door's
    ``ci_green`` refuses. An UNLINKED PR is still allowed. Set
    ICDEV_GH_PR_MERGE_GUARD=0 to disable. Fails OPEN on any error.
    """
    return shared_checks.check_gh_pr_merge_bypass(
        tool_name, tool_input, repo_root=REPO_ROOT
    ) or ""


def check_network_egress(tool_name: str, tool_input: dict) -> str:
    """Record — and, when enforcing, refuse — egress to an unapproved host.

    This is the ONLY network control on the spawned-CLI surface:
    ``tools/agents/adapters/claude_cli.py`` runs Claude Code with
    ``--dangerously-skip-permissions`` (ADR D394), so the vendor prompt is off
    and neither in-process gate is in that process's path.

    Monitor-only by default — findings are appended to
    ``.tmp/egress_findings.jsonl`` and the call proceeds. Flip
    ``agent_egress.enforce`` in ``args/agent_egress_policy.yaml`` or set
    ICDEV_EGRESS_GUARD_ENFORCE=1 to block. ICDEV_EGRESS_GUARD=0 disables it.
    Fails OPEN on any error. See the docstring on
    ``shared_checks.check_network_egress`` for the evasion boundary — it is a
    tripwire with named blind spots, not a network boundary.
    """
    return shared_checks.check_network_egress(
        tool_name, tool_input, repo_root=REPO_ROOT
    ) or ""


def check_agent_rules(tool_name: str, tool_input: dict) -> str:
    """Refuse a call an ENFORCING agent rule matched (agov-det-06).

    Additive: runs after every hardcoded block, and only a rule that both sets
    ``enforce: true`` and lives in the operator directory
    (``args/agent_rules_enforce/``, or ``ICDEV_AGENT_ENFORCE_RULES_DIR``) can
    produce a refusal here. Everything else matched is recorded to
    ``agent_findings`` and allowed. Set ICDEV_AGENT_DETECT=0 to disable. Fails
    OPEN on any error.
    """
    return shared_checks.check_agent_rules(
        tool_name, tool_input, repo_root=REPO_ROOT
    ) or ""


#: Every blocking check ``main()`` runs, named as it is named in shared_checks,
#: in evaluation order. Declared rather than inferred because ``main()`` calls
#: several of them through their ``is_*`` predicate rather than their ``check_*``
#: wrapper, so no amount of grepping the source recovers the set reliably.
#:
#: ``tests/hooks/test_hook_parity.py`` asserts this equals
#: ``hook_compat.HEADLESS_CHECKS`` as a SET, and separately that each entry here
#: is genuinely reached from ``main()`` — a declaration nothing verifies is how
#: check_git_danger sat in shared_checks for a whole slice without ever running.
HOOK_CHECKS = (
    "check_env_file_access",
    "check_dangerous_rm",
    "check_git_danger",
    "check_default_branch_push",
    "check_append_only_write",
    "check_direct_sqlite_usage",
    "check_file_access_tiers",
    "check_write_outside_worktree",
    "check_branch_deletion",
    "check_worktree_path",
    "check_gh_pr_merge_bypass",
    "check_network_egress",
    "check_agent_rules",
    "check_review_loop_precommit",
)

#: shared_checks name -> the identifier ``main()`` actually calls. Lets the
#: parity test prove HOOK_CHECKS describes the code rather than trusting it.
HOOK_CHECK_CALLSITES = {
    "check_env_file_access": "is_env_file_access",
    "check_dangerous_rm": "is_dangerous_rm_command",
    "check_git_danger": "check_git_danger",
    "check_default_branch_push": "check_default_branch_push",
    "check_append_only_write": "is_append_only_table_modification",
    "check_direct_sqlite_usage": "is_direct_sqlite_usage",
    "check_file_access_tiers": "check_file_access_tiers",
    "check_write_outside_worktree": "check_write_outside_worktree",
    "check_branch_deletion": "check_branch_deletion",
    "check_worktree_path": "check_worktree_path",
    "check_gh_pr_merge_bypass": "check_gh_pr_merge_bypass",
    "check_network_egress": "check_network_egress",
    "check_agent_rules": "check_agent_rules",
    "check_review_loop_precommit": "run_review_loop_precommit",
}

#: What each check in HOOK_CHECKS needs on disk, relative to REPO_ROOT, beyond
#: this file and the stdlib. ``None`` means "nothing" — it runs anywhere.
#:
#: This is what makes the scaffolded-project subset MEASURED rather than
#: claimed. `icdev init` copies args/ but no tools/, so the three checks that
#: reach into ICDEV's own modules cannot run in a generated project; each one
#: fails OPEN inside shared_checks, which is correct behaviour and completely
#: invisible. :func:`payload_status` names them instead.
HOOK_CHECK_REQUIREMENTS = {
    "check_env_file_access": None,
    "check_dangerous_rm": None,
    "check_git_danger": None,
    # A `git` subprocess in the session's own directory, nothing on disk.
    "check_default_branch_push": None,
    "check_append_only_write": None,
    "check_direct_sqlite_usage": None,
    "check_branch_deletion": None,
    # Needs nothing on disk: linkage is a branch-NAME convention plus a `git` /
    # `gh` subprocess, both of which a scaffolded project has or does not
    # independently of what `icdev init` copied. It fails open where it cannot
    # resolve, so it is genuinely active everywhere the hook loads.
    "check_gh_pr_merge_bypass": None,
    "check_file_access_tiers": "args/file_access_tiers.yaml",
    "check_network_egress": "args/agent_egress_policy.yaml",
    "check_worktree_path": "tools/git/worktree_paths.py",
    "check_agent_rules": "tools/agent_detect/gate.py",
    "check_review_loop_precommit": "tools/quality/review_loop.py",
}


def payload_status() -> dict:
    """Which checks can run where this hook is installed, and why the rest cannot.

    Existence of the dependency only — whether an operator then switched a
    check off through its YAML or an env toggle is runtime policy, not a
    packaging fact, and this reports packaging facts.
    """
    active, inert = [], []
    for check in HOOK_CHECKS:
        requirement = HOOK_CHECK_REQUIREMENTS.get(check)
        if requirement is None or (REPO_ROOT / requirement).exists():
            active.append(check)
        else:
            inert.append({"check": check, "missing": requirement})
    return {
        "root": str(REPO_ROOT),
        "implementation": str(
            next(
                (c for c in _payload_module_candidates(PAYLOAD_MODULES[0])
                 if c.is_file()),
                "",
            )
        ),
        "active": active,
        "inert": inert,
    }


def _self_test() -> int:
    """Print the payload status. Exit 0 — the hook loaded, which is the point."""
    status = payload_status()
    print(json.dumps(status, indent=2))
    if status["inert"]:
        names = ", ".join(i["check"] for i in status["inert"])
        print(
            f"\n{len(status['inert'])} check(s) inert here (dependency absent): "
            f"{names}.\nThis is expected in a project scaffolded by `icdev init` "
            "— see docs/features/exa-bench-10-packaged-hook-payload.md.",
            file=sys.stderr,
        )
    return 0


#: Per-check off switches, in the order :func:`main` runs the checks — one per
#: entry in :data:`HOOK_CHECKS`, and ``tests/hooks/test_shared_checks.py`` pins
#: that correspondence. Several predate this change and are read a second time
#: inside the check itself, which is harmless: naming every check's switch in
#: one table is what makes "which of these can actually refuse right now"
#: answerable without reading the whole file.
CHECK_KILL_SWITCHES = {
    "env_file_access": "ICDEV_ENV_FILE_GUARD",
    "dangerous_rm": "ICDEV_DANGEROUS_RM_GUARD",
    "git_danger": "ICDEV_GIT_DANGER_GUARD",
    "default_branch_push": "ICDEV_DEFAULT_BRANCH_PUSH_GUARD",
    "append_only_write": "ICDEV_APPEND_ONLY_GUARD",
    "direct_sqlite_usage": "ICDEV_DIRECT_SQLITE_GUARD",
    "file_access_tiers": "ICDEV_FILE_ACCESS_TIERS_GUARD",
    "write_outside_worktree": "ICDEV_WRITE_BOUNDARY_GUARD",
    "branch_deletion": "ICDEV_BRANCH_DELETE_GUARD",
    "worktree_path": "ICDEV_WORKTREE_GUARD",
    "gh_pr_merge_bypass": "ICDEV_GH_PR_MERGE_GUARD",
    "network_egress": "ICDEV_EGRESS_GUARD",
    "agent_rules": "ICDEV_AGENT_DETECT",
    "review_loop_precommit": "ICDEV_REVIEW_LOOP_PRECOMMIT",
}

def check_enabled(check: str) -> bool:
    """False only for a check whose switch is off by a JUSTIFIED override: a
    reason and an unexpired expiry, logged (item 5)."""
    env = CHECK_KILL_SWITCHES.get(check)
    if not env:
        return True
    return not shared_checks.guard_override_active(env)


def main():
    if "--self-test" in sys.argv[1:]:
        sys.exit(_self_test())
    tool_name = ""
    try:
        input_data = json.load(sys.stdin)
        tool_name = input_data.get("tool_name", "")
        tool_input = input_data.get("tool_input", {})
        # The session shell's directory, for checks that act on the repository
        # the command runs in rather than on this hook's REPO_ROOT.
        session_cwd = input_data.get("cwd", "") or ""

        # (check name, callable returning a refusal reason or "")
        checks = (
            # Block .env file access
            ("env_file_access", lambda: (
                shared_checks.ENV_FILE_BLOCK_REASON
                if is_env_file_access(tool_name, tool_input) else "")),
            # Block dangerous rm commands
            ("dangerous_rm", lambda: (
                shared_checks.DANGEROUS_RM_BLOCK_REASON
                if tool_name == "Bash"
                and is_dangerous_rm_command(tool_input.get("command", "")) else "")),
            # Block destructive git commands (OPT-51). Third, exactly where
            # HEADLESS_CHECKS runs it — the two paths block the same set in the
            # same order (exa-bench-06).
            ("git_danger", lambda: check_git_danger(tool_name, tool_input)),
            # Never push to the repository's default branch (omx-guard-08):
            # work lands through a PR, on every remote, protected or not.
            ("default_branch_push",
             lambda: check_default_branch_push(tool_name, tool_input, session_cwd)),
            # Block modification of all append-only tables (NIST 800-53 AU, D6)
            ("append_only_write", lambda: (
                shared_checks.APPEND_ONLY_BLOCK_REASON
                if is_append_only_table_modification(tool_name, tool_input) else "")),
            # Block direct sqlite3.connect() — use get_connection() instead
            ("direct_sqlite_usage", lambda: (
                shared_checks.DIRECT_SQLITE_BLOCK_REASON
                if is_direct_sqlite_usage(tool_name, tool_input) else "")),
            # Check tiered file access control (D-ORCH-8)
            ("file_access_tiers", lambda: check_file_access_tiers(tool_name, tool_input)),
            # Keep a write inside the worktree (exa-bench-07). Runs right after
            # the tiers because it is their complement: they say which file,
            # this says where — a glob list cannot express "anywhere but here".
            ("write_outside_worktree",
             lambda: check_write_outside_worktree(tool_name, tool_input)),
            # Never delete a remote branch that still holds unmerged work
            ("branch_deletion", lambda: check_branch_deletion(tool_name, tool_input)),
            # Keep worktrees out of shared temp dirs where two sessions collide
            ("worktree_path", lambda: check_worktree_path(tool_name, tool_input)),
            # Refuse a raw `gh pr merge` on a kanban-linked PR (kpr-rvfy-05).
            # The 13-gate door in tools/kanban/land.py already exists; this is
            # the only place the interactive/agent path can be sent to it.
            # Scoped to LINKED PRs — an unlinked one has no task to mark done.
            ("gh_pr_merge_bypass",
             lambda: check_gh_pr_merge_bypass(tool_name, tool_input)),
            # Network egress (exa-bench-08). Monitor-only by default: it records
            # the finding and returns "" so the call proceeds. This is the only
            # network control that reaches the
            # --dangerously-skip-permissions session.
            ("network_egress", lambda: check_network_egress(tool_name, tool_input)),
            # AGOV declarative rules — LAST of the refusals, and additive only
            # (agov-det-06). Every block above is hardcoded and stays that way;
            # this one is the data-driven check, monitor-only unless an operator
            # opted a rule into enforcement in args/agent_rules_enforce/. It
            # fails open.
            ("agent_rules", lambda: check_agent_rules(tool_name, tool_input)),
            # Self-green staged changes before a git commit (warn-only by default)
            ("review_loop_precommit",
             lambda: run_review_loop_precommit(tool_name, tool_input)),
        )

        for name, run in checks:
            if not check_enabled(name):
                continue
            reason = run() or ""
            if not reason:
                continue
            _record_refusal(name, tool_name, tool_input, reason)  # item 4: logged, then refused
            print(reason, file=sys.stderr)
            sys.exit(2)

        sys.exit(0)

    except json.JSONDecodeError as exc:
        _internal_error(f"malformed hook input: {exc}")
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001 -- routed to _internal_error, never swallowed
        _internal_error(f"{type(exc).__name__}: {exc}", tool_name)


if __name__ == "__main__":
    main()
