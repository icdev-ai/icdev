#!/usr/bin/env python3

from tools.logging.icdev_logger import get_logger
# CUI // SP-CTI
"""Gap handlers — MCP tool handlers for CLI tools not yet exposed via MCP.

These 55 handler functions bridge the gap between existing CLI tools and
the unified MCP gateway server.  Each handler follows one of two patterns:

  Pattern A (preferred): Direct Python import when tool has a clean API.
  Pattern B (fallback):  Subprocess wrapper invoking CLI with --json flag.

All handlers accept args: dict and return dict (JSON-serializable).
Organized by category matching the tool_registry.py categories.
"""

import argparse
import contextlib
import io
import json
import os
import subprocess
import sys
from tools.db.storage import get_connection
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent.parent
DB_PATH = Path(os.environ.get("ICDEV_DB_PATH", str(BASE_DIR / "data" / "icdev.db")))

# Classification marker stamped on every Cortex-backed handler response, matching
# tools/mcp/cortex_server.py so the cot_invoke / cod_invoke / nlq_query adapters
# are indistinguishable from the native cortex_* tools downstream.
CORTEX_CLASSIFICATION = "CUI // SP-CTI"

logger = get_logger("mcp.gap_handlers")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _run_cli(script_path: str, cli_args: list = None, timeout: int = 300) -> dict:
    """Run a CLI tool as subprocess with --json output.

    Args:
        script_path: Relative path from BASE_DIR (e.g. "tools/testing/production_audit.py").
        cli_args: Additional CLI arguments.
        timeout: Subprocess timeout in seconds.

    Returns:
        Parsed JSON dict on success, or {"error": ...} on failure.
    """
    cmd = [sys.executable, str(BASE_DIR / script_path), "--json"]
    if cli_args:
        cmd.extend(cli_args)

    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd=str(BASE_DIR),
            stdin=subprocess.DEVNULL,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            try:
                return json.loads(proc.stdout)
            except json.JSONDecodeError:
                return {"output": proc.stdout[:4000], "returncode": 0}
        return {
            "error": proc.stderr[:2000] if proc.stderr else f"Exit code {proc.returncode}",
            "stdout": proc.stdout[:2000] if proc.stdout else "",
            "returncode": proc.returncode,
        }
    except subprocess.TimeoutExpired:
        return {"error": f"Timeout after {timeout}s", "script": script_path}
    except FileNotFoundError:
        return {"error": f"Script not found: {script_path}"}
    except Exception as exc:
        return {"error": str(exc)}


#: R14: the role a stdio MCP server runs as, set by the operator in the server's
#: launch profile (e.g. the ``env`` block of .mcp.json). Never read inside an HTTP
#: request, where the authenticated ``g.user_role`` is the role.
MCP_ROLE_ENV = "ICDEV_MCP_ROLE"


def _authenticated_mcp_role() -> str:
    """The caller's role from AUTHENTICATION, never from the call (R14).

    Inside an HTTP request (the SaaS MCP transport): ``g.user_role``, set by the
    auth middleware -- the server's environment does not apply to a remote caller.
    Outside one (stdio): ``$ICDEV_MCP_ROLE`` from the server's launch profile.
    """
    try:
        from flask import g, has_request_context
    except ImportError:
        has_request_context = None
    if has_request_context is not None and has_request_context():
        return str(getattr(g, "user_role", "") or "").strip()
    return os.environ.get(MCP_ROLE_ENV, "").strip()


def _mcp_authz_gate(tool_name: str, args: dict) -> dict | None:
    """Fail-closed MCP per-tool RBAC gate (D261).

    Returns an error dict when the call is NOT authorized (so the caller can
    return it directly), or None when the call may proceed.

    Authorization is deny-by-default on the AUTHENTICATED role
    (``_authenticated_mcp_role``). It used to read ``args["mcp_role"]`` /
    ``args["role"]`` -- the caller asserting its own role (R14); any such
    argument is now ignored. With no authenticated role the call is denied.
    ``ICDEV_MCP_AUTHZ_BYPASS`` is an explicit test/dev opt-out, mirroring the
    dashboard's ICDEV_AUTH_BYPASS. State-changing DSOC tools (RTBH/flowspec) are
    gated with this so an ungated MCP client cannot inject routing actions.
    """
    if os.environ.get("ICDEV_MCP_AUTHZ_BYPASS", "").lower() in ("1", "true", "yes"):
        return None
    role = _authenticated_mcp_role()
    if not role:
        return {
            "error": "authorization required: no authenticated MCP role (fail-closed); "
                     f"stdio servers set {MCP_ROLE_ENV} in their launch profile",
            "authorized": False,
            "tool": tool_name,
        }
    try:
        from tools.security.mcp_tool_authorizer import MCPToolAuthorizer
        decision = MCPToolAuthorizer().authorize(role, tool_name)
    except Exception as exc:  # noqa: BLE001 — authorizer failure must fail closed
        return {
            "error": f"authorization unavailable (fail-closed): {exc}",
            "authorized": False,
            "tool": tool_name,
        }
    if not decision.get("allowed"):
        return {
            "error": f"unauthorized: {decision.get('reason', 'denied')}",
            "authorized": False,
            "role": role,
            "tool": tool_name,
        }
    return None


# ===========================================================================
# Category: translation (Phase 43 — Cross-Language Translation)
# ===========================================================================


def handle_translate_code(args: dict) -> dict:
    """Full 5-phase translation pipeline."""
    cli_args = []
    for flag, key in [
        ("--source-path", "source_path"),
        ("--source-language", "source_language"),
        ("--target-language", "target_language"),
        ("--output-dir", "output_dir"),
        ("--project-id", "project_id"),
        ("--candidates", "candidates"),
    ]:
        if args.get(key):
            cli_args.extend([flag, str(args[key])])
    if args.get("validate"):
        cli_args.append("--validate")
    if args.get("dry_run"):
        cli_args.append("--dry-run")
    if args.get("compliance_bridge"):
        cli_args.append("--compliance-bridge")
    return _run_cli("tools/translation/translation_manager.py", cli_args, timeout=600)


def handle_extract_source_ir(args: dict) -> dict:
    """Phase 1: Extract source code to language-agnostic IR."""
    cli_args = []
    for flag, key in [
        ("--source-path", "source_path"),
        ("--language", "language"),
        ("--output-ir", "output_ir"),
        ("--project-id", "project_id"),
    ]:
        if args.get(key):
            cli_args.extend([flag, str(args[key])])
    return _run_cli("tools/translation/source_extractor.py", cli_args)


def handle_translate_unit(args: dict) -> dict:
    """Phase 3: LLM-based code translation from IR."""
    cli_args = []
    for flag, key in [
        ("--ir-file", "ir_file"),
        ("--source-language", "source_language"),
        ("--target-language", "target_language"),
        ("--output-dir", "output_dir"),
        ("--candidates", "candidates"),
    ]:
        if args.get(key):
            cli_args.extend([flag, str(args[key])])
    return _run_cli("tools/translation/code_translator.py", cli_args, timeout=600)


def handle_map_dependencies(args: dict) -> dict:
    """Cross-language dependency equivalence lookup."""
    cli_args = []
    for flag, key in [
        ("--source-language", "source_language"),
        ("--target-language", "target_language"),
        ("--imports", "imports"),
    ]:
        if args.get(key):
            cli_args.extend([flag, str(args[key])])
    return _run_cli("tools/translation/dependency_mapper.py", cli_args, timeout=60)


def handle_check_types(args: dict) -> dict:
    """Phase 2: Type system compatibility pre-check."""
    cli_args = []
    for flag, key in [
        ("--ir-file", "ir_file"),
        ("--source-language", "source_language"),
        ("--target-language", "target_language"),
    ]:
        if args.get(key):
            cli_args.extend([flag, str(args[key])])
    return _run_cli("tools/translation/type_checker.py", cli_args)


def handle_assemble_project(args: dict) -> dict:
    """Phase 4: Assemble translated units into project structure."""
    cli_args = []
    for flag, key in [
        ("--ir-list", "ir_list"),
        ("--output-dir", "output_dir"),
        ("--project-template", "project_template"),
    ]:
        if args.get(key):
            cli_args.extend([flag, str(args[key])])
    return _run_cli("tools/translation/project_assembler.py", cli_args)


def handle_validate_translation(args: dict) -> dict:
    """Phase 5: Validate translated output + repair loop."""
    cli_args = []
    for flag, key in [
        ("--output-dir", "output_dir"),
        ("--source-language", "source_language"),
        ("--target-language", "target_language"),
    ]:
        if args.get(key):
            cli_args.extend([flag, str(args[key])])
    return _run_cli("tools/translation/translation_validator.py", cli_args)


def handle_translate_tests(args: dict) -> dict:
    """Translate test suites across languages."""
    cli_args = []
    for flag, key in [
        ("--source-test-dir", "source_test_dir"),
        ("--source-language", "source_language"),
        ("--target-language", "target_language"),
        ("--output-dir", "output_dir"),
        ("--ir-file", "ir_file"),
    ]:
        if args.get(key):
            cli_args.extend([flag, str(args[key])])
    return _run_cli("tools/translation/test_translator.py", cli_args, timeout=600)


def handle_map_features(args: dict) -> dict:
    """Feature mapping rules lookup for language pairs."""
    cli_args = []
    if args.get("rule_path"):
        cli_args.extend(["--rule-path", args["rule_path"]])
    if args.get("validate"):
        cli_args.append("--validate")
    return _run_cli("tools/translation/feature_map.py", cli_args, timeout=60)


# ===========================================================================
# Category: dx (Phase 34 — Universal AI Companion)
# ===========================================================================


def handle_companion_setup(args: dict) -> dict:
    """Auto-detect AI tools and generate instruction files + MCP configs."""
    cli_args = ["--setup"]
    if args.get("all_platforms"):
        cli_args.append("--all")
    if args.get("platforms"):
        cli_args.extend(["--platforms", args["platforms"]])
    if args.get("write"):
        cli_args.append("--write")
    if args.get("dry_run"):
        cli_args.append("--dry-run")
    return _run_cli("tools/dx/companion.py", cli_args)


def handle_detect_ai_tools(args: dict) -> dict:
    """Detect installed AI coding tools from environment."""
    return _run_cli("tools/dx/tool_detector.py", [], timeout=30)


def handle_generate_instructions(args: dict) -> dict:
    """Generate instruction files for AI coding tool platforms."""
    cli_args = []
    if args.get("all_platforms"):
        cli_args.append("--all")
    if args.get("platform"):
        cli_args.extend(["--platform", args["platform"]])
    if args.get("write"):
        cli_args.append("--write")
    return _run_cli("tools/dx/instruction_generator.py", cli_args)


def handle_generate_mcp_configs(args: dict) -> dict:
    """Generate MCP config files for AI coding tool platforms."""
    cli_args = []
    if args.get("all_platforms"):
        cli_args.append("--all")
    if args.get("platform"):
        cli_args.extend(["--platform", args["platform"]])
    if args.get("write"):
        cli_args.append("--write")
    return _run_cli("tools/dx/mcp_config_generator.py", cli_args)


def handle_translate_skills(args: dict) -> dict:
    """Translate Claude Code skills to other AI tool formats."""
    cli_args = []
    if args.get("all_platforms"):
        cli_args.append("--all")
    if args.get("platform"):
        cli_args.extend(["--platform", args["platform"]])
    if args.get("skills"):
        cli_args.extend(["--skills", args["skills"]])
    if args.get("write"):
        cli_args.append("--write")
    if args.get("list_skills"):
        cli_args.append("--list")
    return _run_cli("tools/dx/skill_translator.py", cli_args)


# ===========================================================================
# Category: cloud (Phase 38 — Cloud-Agnostic Architecture)
# ===========================================================================


def handle_csp_monitor_scan(args: dict) -> dict:
    """Scan CSP services for updates and changes."""
    cli_args = ["--scan"]
    if args.get("all_csps"):
        cli_args.append("--all")
    if args.get("csp"):
        cli_args.extend(["--csp", args["csp"]])
    return _run_cli("tools/cloud/csp_monitor.py", cli_args, timeout=120)


def handle_csp_changelog(args: dict) -> dict:
    """Generate CSP changelog with recommendations."""
    cli_args = ["--generate"]
    if args.get("days"):
        cli_args.extend(["--days", str(args["days"])])
    if args.get("summary_only"):
        cli_args = ["--summary"]
    return _run_cli("tools/cloud/csp_changelog.py", cli_args)


def handle_validate_region(args: dict) -> dict:
    """Validate CSP region compliance certifications."""
    cli_args = []
    action = args.get("action", "validate")
    cli_args.append(action)
    if args.get("csp"):
        cli_args.extend(["--csp", args["csp"]])
    if args.get("region"):
        cli_args.extend(["--region", args["region"]])
    if args.get("frameworks"):
        cli_args.extend(["--frameworks", args["frameworks"]])
    if args.get("impact_level"):
        cli_args.extend(["--impact-level", args["impact_level"]])
    return _run_cli("tools/cloud/region_validator.py", cli_args)


def handle_cloud_mode_status(args: dict) -> dict:
    """Check current cloud mode and configuration."""
    cli_args = []
    action = args.get("action", "status")
    cli_args.append(f"--{action}")
    return _run_cli("tools/cloud/cloud_mode_manager.py", cli_args, timeout=30)


def handle_csp_health_check(args: dict) -> dict:
    """Check health of all configured CSP services."""
    return _run_cli("tools/cloud/csp_health_checker.py", ["--check"], timeout=60)


# ===========================================================================
# Category: registry (Phase 36 — Evolutionary Intelligence)
# ===========================================================================


def handle_register_child(args: dict) -> dict:
    """Register a child application in the registry."""
    cli_args = ["--register"]
    if args.get("name"):
        cli_args.extend(["--name", args["name"]])
    if args.get("type"):
        cli_args.extend(["--type", args["type"]])
    return _run_cli("tools/registry/child_registry.py", cli_args)


def handle_list_children(args: dict) -> dict:
    """List all registered child applications."""
    return _run_cli("tools/registry/child_registry.py", ["--list"])


def handle_get_genome(args: dict) -> dict:
    """Get current capability genome version."""
    cli_args = []
    if args.get("history"):
        cli_args.append("--history")
    else:
        cli_args.append("--get")
    return _run_cli("tools/registry/genome_manager.py", cli_args)


def handle_evaluate_capability(args: dict) -> dict:
    """Evaluate a capability across 6 dimensions."""
    cli_args = ["--evaluate"]
    if args.get("data"):
        cli_args.extend(["--data", json.dumps(args["data"]) if isinstance(args["data"], dict) else args["data"]])
    return _run_cli("tools/registry/capability_evaluator.py", cli_args)


def handle_list_staging(args: dict) -> dict:
    """List capability staging environments."""
    return _run_cli("tools/registry/staging_manager.py", ["--list"])


def handle_list_propagations(args: dict) -> dict:
    """List capability propagation log."""
    return _run_cli("tools/registry/propagation_manager.py", ["--list"])


def handle_absorption_candidates(args: dict) -> dict:
    """Get capabilities ready for genome absorption."""
    return _run_cli("tools/registry/absorption_engine.py", ["--candidates"])


def handle_unevaluated_behaviors(args: dict) -> dict:
    """Get unevaluated learned behaviors from children."""
    return _run_cli("tools/registry/learning_collector.py", ["--unevaluated"])


def handle_cross_pollination_candidates(args: dict) -> dict:
    """Find cross-pollination candidates between children."""
    return _run_cli("tools/registry/cross_pollinator.py", ["--candidates"])


# ===========================================================================
# Category: security_agentic (Phase 45 — OWASP Agentic AI Security)
# ===========================================================================


def handle_scan_code_patterns(args: dict) -> dict:
    """Scan for dangerous code patterns across 6 languages."""
    try:
        from tools.security.code_pattern_scanner import CodePatternScanner

        scanner = CodePatternScanner()
        project_dir = args.get("project_dir")
        if project_dir:
            results = scanner.scan_directory(project_dir)
            if args.get("gate"):
                gate = scanner.evaluate_gate(results)
                return {"scan_results": results, "gate": gate}
            return results
        return {"error": "Provide 'project_dir'"}
    except ImportError:
        cli_args = []
        if args.get("project_dir"):
            cli_args.extend(["--project-dir", args["project_dir"]])
        if args.get("gate"):
            cli_args.append("--gate")
        return _run_cli("tools/security/code_pattern_scanner.py", cli_args)


def handle_validate_tool_chain(args: dict) -> dict:
    """Validate tool call chain against security rules."""
    cli_args = []
    if args.get("rules"):
        cli_args.append("--rules")
    if args.get("gate"):
        cli_args.append("--gate")
    if args.get("project_id"):
        cli_args.extend(["--project-id", args["project_id"]])
    return _run_cli("tools/security/tool_chain_validator.py", cli_args)


def handle_validate_agent_output(args: dict) -> dict:
    """Validate agent output for classification leaks and PII."""
    cli_args = []
    if args.get("text"):
        cli_args.extend(["--text", args["text"]])
    if args.get("gate"):
        cli_args.append("--gate")
    if args.get("project_id"):
        cli_args.extend(["--project-id", args["project_id"]])
    return _run_cli("tools/security/agent_output_validator.py", cli_args)


def handle_score_agent_trust(args: dict) -> dict:
    """Compute or check agent trust score."""
    cli_args = []
    if args.get("agent_id"):
        cli_args.extend(["--agent-id", args["agent_id"]])
    if args.get("score"):
        cli_args.append("--score")
    elif args.get("check"):
        cli_args.append("--check")
    elif args.get("all_agents"):
        cli_args.append("--all")
    if args.get("gate"):
        cli_args.append("--gate")
    if args.get("project_id"):
        cli_args.extend(["--project-id", args["project_id"]])
    return _run_cli("tools/security/agent_trust_scorer.py", cli_args)


def handle_check_mcp_authorization(args: dict) -> dict:
    """Check MCP per-tool RBAC authorization."""
    cli_args = []
    if args.get("check"):
        cli_args.append("--check")
    if args.get("list_permissions"):
        cli_args.append("--list")
    if args.get("validate"):
        cli_args.append("--validate")
    if args.get("role"):
        cli_args.extend(["--role", args["role"]])
    if args.get("tool"):
        cli_args.extend(["--tool", args["tool"]])
    return _run_cli("tools/security/mcp_tool_authorizer.py", cli_args)


def handle_ai_telemetry_summary(args: dict) -> dict:
    """Get AI usage telemetry summary."""
    cli_args = ["--summary"]
    return _run_cli("tools/security/ai_telemetry_logger.py", cli_args)


def handle_generate_ai_bom(args: dict) -> dict:
    """Generate AI Bill of Materials."""
    cli_args = []
    if args.get("project_id"):
        cli_args.extend(["--project-id", args["project_id"]])
    if args.get("project_dir"):
        cli_args.extend(["--project-dir", args["project_dir"]])
    if args.get("gate"):
        cli_args.append("--gate")
    return _run_cli("tools/security/ai_bom_generator.py", cli_args)


def handle_run_atlas_red_team(args: dict) -> dict:
    """Run ATLAS red teaming tests (opt-in)."""
    cli_args = []
    if args.get("project_id"):
        cli_args.extend(["--project-id", args["project_id"]])
    if args.get("technique"):
        cli_args.extend(["--technique", args["technique"]])
    if args.get("behavioral"):
        cli_args.append("--behavioral")
    if args.get("brt_technique"):
        cli_args.extend(["--brt-technique", args["brt_technique"]])
    return _run_cli("tools/security/atlas_red_team.py", cli_args)


def handle_detect_behavioral_drift(args: dict) -> dict:
    """Detect behavioral drift in agent telemetry."""
    cli_args = ["--drift"]
    if args.get("agent_id"):
        cli_args.extend(["--agent-id", args["agent_id"]])
    return _run_cli("tools/security/ai_telemetry_logger.py", cli_args)


# ===========================================================================
# Category: testing (Production Gates & Validation)
# ===========================================================================


def handle_audit_chain_sweep(args: dict) -> dict:
    """Verify the whole audit_trail hash chain (exa-audit-04)."""
    cli_args = ["--json"]
    if args.get("gate"):
        cli_args.append("--gate")
    if args.get("verify_signatures"):
        cli_args.append("--verify-signatures")
    if args.get("db_path"):
        cli_args.extend(["--db-path", args["db_path"]])
    return _run_cli("tools/audit/chain_sweep.py", cli_args, timeout=300)


def handle_production_audit(args: dict) -> dict:
    """Run 30-check production readiness audit."""
    cli_args = []
    if args.get("category"):
        cli_args.extend(["--category", args["category"]])
    if args.get("gate"):
        cli_args.append("--gate")
    return _run_cli("tools/testing/production_audit.py", cli_args, timeout=300)


def handle_production_remediate(args: dict) -> dict:
    """Auto-fix production audit blockers."""
    cli_args = []
    if args.get("auto"):
        cli_args.append("--auto")
    if args.get("dry_run"):
        cli_args.append("--dry-run")
    if args.get("check_id"):
        cli_args.extend(["--check-id", args["check_id"]])
    if args.get("skip_audit"):
        cli_args.append("--skip-audit")
    return _run_cli("tools/testing/production_remediate.py", cli_args, timeout=300)


def handle_validate_claude_dir(args: dict) -> dict:
    """Validate .claude directory governance alignment."""
    return _run_cli("tools/testing/claude_dir_validator.py", [], timeout=60)


def handle_health_check(args: dict) -> dict:
    """Run full system health check."""
    return _run_cli("tools/testing/health_check.py", [], timeout=60)


def handle_validate_screenshot(args: dict) -> dict:
    """Vision LLM screenshot validation."""
    cli_args = []
    if args.get("check"):
        cli_args.append("--check")
    if args.get("image"):
        cli_args.extend(["--image", args["image"]])
    if args.get("assertion"):
        cli_args.extend(["--assert", args["assertion"]])
    if args.get("batch_dir"):
        cli_args.extend(["--batch-dir", args["batch_dir"]])
    return _run_cli("tools/testing/screenshot_validator.py", cli_args, timeout=120)


def handle_run_e2e_tests(args: dict) -> dict:
    """Run E2E tests via Playwright."""
    cli_args = []
    if args.get("discover"):
        cli_args.append("--discover")
    if args.get("run_all"):
        cli_args.append("--run-all")
    if args.get("test_file"):
        cli_args.extend(["--test-file", args["test_file"]])
    if args.get("validate_screenshots"):
        cli_args.append("--validate-screenshots")
    return _run_cli("tools/testing/e2e_runner.py", cli_args, timeout=600)


# ===========================================================================
# Category: installer (Phase 33 — Modular Installation)
# ===========================================================================


def handle_install_modules(args: dict) -> dict:
    """Run modular installer."""
    cli_args = []
    if args.get("profile"):
        cli_args.extend(["--profile", args["profile"]])
    if args.get("compliance"):
        cli_args.extend(["--compliance", args["compliance"]])
    if args.get("platform"):
        cli_args.extend(["--platform", args["platform"]])
    if args.get("add_module"):
        cli_args.extend(["--add-module", args["add_module"]])
    if args.get("status"):
        cli_args.append("--status")
    if args.get("upgrade"):
        cli_args.append("--upgrade")
    return _run_cli("tools/installer/installer.py", cli_args)


def handle_validate_module_registry(args: dict) -> dict:
    """Validate module dependency resolution."""
    return _run_cli("tools/installer/module_registry.py", ["--validate"])


def handle_list_compliance_postures(args: dict) -> dict:
    """List available compliance posture configurations."""
    return _run_cli("tools/installer/compliance_configurator.py", ["--list-postures"])


def handle_generate_platform_artifacts(args: dict) -> dict:
    """Generate platform deployment artifacts."""
    cli_args = ["--generate"]
    if args.get("target"):
        cli_args.append(args["target"])
    if args.get("modules"):
        cli_args.extend(["--modules", args["modules"]])
    if args.get("output"):
        cli_args.extend(["--output", args["output"]])
    return _run_cli("tools/installer/platform_setup.py", cli_args)


# ===========================================================================
# Category: misc (Various uncategorized gaps)
# ===========================================================================


def handle_register_external_patterns(args: dict) -> dict:
    """Register external framework analysis as innovation signals."""
    cli_args = []
    if args.get("source"):
        cli_args.extend(["--source", args["source"]])
    if args.get("pattern_file"):
        cli_args.extend(["--pattern-file", args["pattern_file"]])
    return _run_cli("tools/security/code_pattern_scanner.py", cli_args)


def handle_analyze_legacy_ui(args: dict) -> dict:
    """Analyze legacy UI screenshots for modernization."""
    cli_args = []
    if args.get("image"):
        cli_args.extend(["--image", args["image"]])
    if args.get("image_dir"):
        cli_args.extend(["--image-dir", args["image_dir"]])
    if args.get("app_id"):
        cli_args.extend(["--app-id", args["app_id"]])
    if args.get("project_id"):
        cli_args.extend(["--project-id", args["project_id"]])
    if args.get("store"):
        cli_args.append("--store")
    if args.get("score_only"):
        cli_args.append("--score-only")
    return _run_cli("tools/modernization/ui_analyzer.py", cli_args, timeout=120)


def handle_generate_profile_md(args: dict) -> dict:
    """Generate PROFILE.md from dev profile."""
    cli_args = []
    if args.get("scope"):
        cli_args.extend(["--scope", args["scope"]])
    if args.get("scope_id"):
        cli_args.extend(["--scope-id", args["scope_id"]])
    if args.get("output"):
        cli_args.extend(["--output", args["output"]])
    if args.get("store"):
        cli_args.append("--store")
    return _run_cli("tools/builder/profile_md_generator.py", cli_args)


def handle_generate_claude_md(args: dict) -> dict:
    """Generate dynamic CLAUDE.md for child applications."""
    cli_args = []
    if args.get("blueprint"):
        cli_args.extend(["--blueprint", args["blueprint"]])
    if args.get("output"):
        cli_args.extend(["--output", args["output"]])
    return _run_cli("tools/builder/claude_md_generator.py", cli_args)


def handle_version_migrate(args: dict) -> dict:
    """Migrate code between language versions."""
    cli_args = []
    for flag, key in [
        ("--source", "source"),
        ("--output", "output"),
        ("--language", "language"),
        ("--from", "from_version"),
        ("--to", "to_version"),
    ]:
        if args.get(key):
            cli_args.extend([flag, str(args[key])])
    return _run_cli("tools/modernization/version_migrator.py", cli_args, timeout=300)


def handle_framework_migrate(args: dict) -> dict:
    """Migrate between application frameworks."""
    cli_args = []
    for flag, key in [
        ("--source", "source"),
        ("--output", "output"),
        ("--from", "from_framework"),
        ("--to", "to_framework"),
    ]:
        if args.get(key):
            cli_args.extend([flag, str(args[key])])
    return _run_cli("tools/modernization/framework_migrator.py", cli_args, timeout=300)


def handle_worktree_manage(args: dict) -> dict:
    """Manage git worktrees for parallel CI/CD."""
    cli_args = []
    if args.get("create"):
        cli_args.append("--create")
    if args.get("list"):
        cli_args.append("--list")
    if args.get("cleanup"):
        cli_args.append("--cleanup")
    if args.get("status"):
        cli_args.append("--status")
    if args.get("task_id"):
        cli_args.extend(["--task-id", args["task_id"]])
    if args.get("target_dir"):
        cli_args.extend(["--target-dir", args["target_dir"]])
    if args.get("worktree_name"):
        cli_args.extend(["--worktree-name", args["worktree_name"]])
    return _run_cli("tools/ci/modules/worktree.py", cli_args)


def handle_nlq_query(args: dict) -> dict:
    """Execute a natural-language query through the governed Cortex Analyst.

    Retargeted at ``cortex.ask(mode='nlq')`` (cxo-adopt-04). The previous body
    never invoked an LLM — it listed tables and told the caller to use the
    dashboard — so the tool advertised NL->SQL and delivered none. The facade
    runs the real NL->SQL path behind the shared injection / SELECT-only safety
    screen and writes the append-only ``cortex_audit`` row.

    ``project_id`` stays in the input_schema (public contract) but has no seam
    on the analyst path; it is accepted and ignored, and echoed back in
    ``ignored_params``.
    """
    query = args.get("query", "")
    if not query:
        return {"error": "query is required"}

    ignored = ["project_id"] if args.get("project_id") is not None else []

    try:
        from tools.cortex import ask
        from tools.cortex.analyst import CortexAnalystError, CortexQueryBlocked

        try:
            result = ask(query, mode="nlq")
        except CortexQueryBlocked as exc:
            governance = getattr(exc, "governance", None)
            return {
                "classification": CORTEX_CLASSIFICATION,
                "status": "blocked",
                "error": str(exc),
                "blocked": True,
                "governance": governance.to_dict() if hasattr(governance, "to_dict") else {},
                "ignored_params": ignored,
            }
        except CortexAnalystError as exc:
            return {"status": "error", "error": str(exc), "ignored_params": ignored}

        return {
            "classification": CORTEX_CLASSIFICATION,
            "status": "ok",
            "query": query,
            "ignored_params": ignored,
            **result.to_dict(),
        }
    except ImportError as exc:
        logger.warning("handle_nlq_query: Cortex analyst unavailable: %s", exc)
        return {"error": f"Cortex analyst subsystem not available: {exc}"}
    except Exception as exc:
        logger.warning("handle_nlq_query: %s", exc)
        return {"error": str(exc)}


# ---------------------------------------------------------------------------
# AI Transparency & Accountability (Phase 48, D307-D315) — 10 tools
# ---------------------------------------------------------------------------


def handle_omb_m25_21_assess(args: dict) -> dict:
    """OMB M-25-21 High-Impact AI assessment."""
    try:
        sys.path.insert(0, str(BASE_DIR / "tools" / "compliance"))
        from omb_m25_21_assessor import OMBM2521Assessor

        assessor = OMBM2521Assessor(db_path=DB_PATH)
        return assessor.assess(args["project_id"], project_dir=args.get("project_dir"))
    except Exception as exc:
        return {"error": str(exc)}


def handle_omb_m26_04_assess(args: dict) -> dict:
    """OMB M-26-04 Unbiased AI assessment."""
    try:
        sys.path.insert(0, str(BASE_DIR / "tools" / "compliance"))
        from omb_m26_04_assessor import OMBM2604Assessor

        assessor = OMBM2604Assessor(db_path=DB_PATH)
        return assessor.assess(args["project_id"], project_dir=args.get("project_dir"))
    except Exception as exc:
        return {"error": str(exc)}


def handle_nist_ai_600_1_assess(args: dict) -> dict:
    """NIST AI 600-1 GenAI Profile assessment."""
    try:
        sys.path.insert(0, str(BASE_DIR / "tools" / "compliance"))
        from nist_ai_600_1_assessor import NISTAI6001Assessor

        assessor = NISTAI6001Assessor(db_path=DB_PATH)
        return assessor.assess(args["project_id"], project_dir=args.get("project_dir"))
    except Exception as exc:
        return {"error": str(exc)}


def handle_gao_ai_assess(args: dict) -> dict:
    """GAO-21-519SP AI Accountability assessment."""
    try:
        sys.path.insert(0, str(BASE_DIR / "tools" / "compliance"))
        from gao_ai_assessor import GAOAIAssessor

        assessor = GAOAIAssessor(db_path=DB_PATH)
        return assessor.assess(args["project_id"], project_dir=args.get("project_dir"))
    except Exception as exc:
        return {"error": str(exc)}


def handle_model_card_generate(args: dict) -> dict:
    """Generate model card per OMB M-26-04 / Google Model Cards format."""
    try:
        sys.path.insert(0, str(BASE_DIR / "tools" / "compliance"))
        from model_card_generator import generate_model_card

        return generate_model_card(args["project_id"], args["model_name"], db_path=DB_PATH)
    except Exception as exc:
        return {"error": str(exc)}


def handle_system_card_generate(args: dict) -> dict:
    """Generate system-level AI card."""
    try:
        sys.path.insert(0, str(BASE_DIR / "tools" / "compliance"))
        from system_card_generator import generate_system_card

        return generate_system_card(args["project_id"], db_path=DB_PATH)
    except Exception as exc:
        return {"error": str(exc)}


def handle_ai_transparency_audit(args: dict) -> dict:
    """Run cross-framework AI transparency audit."""
    try:
        sys.path.insert(0, str(BASE_DIR / "tools" / "compliance"))
        from ai_transparency_audit import run_transparency_audit

        return run_transparency_audit(args["project_id"], args.get("project_dir"), db_path=DB_PATH)
    except Exception as exc:
        return {"error": str(exc)}


def handle_confabulation_check(args: dict) -> dict:
    """Check text for confabulation indicators."""
    try:
        sys.path.insert(0, str(BASE_DIR / "tools" / "security"))
        from confabulation_detector import check_output

        return check_output(args["project_id"], args["text"], db_path=DB_PATH)
    except Exception as exc:
        return {"error": str(exc)}


def handle_ai_inventory_register(args: dict) -> dict:
    """Register an AI use case in the OMB M-25-21 inventory."""
    try:
        sys.path.insert(0, str(BASE_DIR / "tools" / "compliance"))
        from ai_inventory_manager import register_ai_component

        return register_ai_component(
            args["project_id"],
            args["name"],
            purpose=args.get("purpose", ""),
            risk_level=args.get("risk_level", "minimal_risk"),
            db_path=DB_PATH,
            mission=args.get("mission", ""),
            operational_context=args.get("operational_context", ""),
            out_of_scope_uses=args.get("out_of_scope_uses", ""),
            decision_role=args.get("decision_role", ""),
            impact_areas=args.get("impact_areas"),
            owner_user_id=args.get("owner_user_id", ""),
            llm_functions=args.get("llm_functions"),
        )
    except Exception as exc:
        return {"error": str(exc)}


def handle_fairness_assess(args: dict) -> dict:
    """Assess fairness and bias compliance per OMB M-26-04."""
    try:
        sys.path.insert(0, str(BASE_DIR / "tools" / "compliance"))
        from fairness_assessor import assess_fairness

        return assess_fairness(args["project_id"], args.get("project_dir"), db_path=DB_PATH)
    except Exception as exc:
        return {"error": str(exc)}


# ---------------------------------------------------------------------------
# AI Accountability (Phase 49, D316-D321) — 8 tools
# ---------------------------------------------------------------------------


def handle_ai_oversight_plan_create(args: dict) -> dict:
    """Register a human oversight plan."""
    try:
        sys.path.insert(0, str(BASE_DIR / "tools" / "compliance"))
        from accountability_manager import _get_connection, _ensure_tables, register_oversight_plan

        conn = _get_connection(DB_PATH)
        _ensure_tables(conn)
        try:
            return register_oversight_plan(
                conn,
                args["project_id"],
                args["plan_name"],
                description=args.get("plan_data", ""),
                created_by=args.get("approved_by", ""),
            )
        finally:
            conn.close()
    except Exception as exc:
        return {"error": str(exc)}


def handle_ai_caio_designate(args: dict) -> dict:
    """Designate a CAIO / responsible AI official."""
    try:
        sys.path.insert(0, str(BASE_DIR / "tools" / "compliance"))
        from accountability_manager import _get_connection, _ensure_tables, designate_caio

        conn = _get_connection(DB_PATH)
        _ensure_tables(conn)
        try:
            return designate_caio(
                conn,
                args["project_id"],
                name=args.get("official_name", args.get("name", "")),
                role=args.get("official_role", args.get("role", "CAIO")),
                organization=args.get("organization", ""),
            )
        finally:
            conn.close()
    except Exception as exc:
        return {"error": str(exc)}


def handle_ai_appeal_file(args: dict) -> dict:
    """File an AI accountability appeal."""
    try:
        sys.path.insert(0, str(BASE_DIR / "tools" / "compliance"))
        from accountability_manager import _get_connection, _ensure_tables, file_appeal

        conn = _get_connection(DB_PATH)
        _ensure_tables(conn)
        try:
            return file_appeal(
                conn,
                args["project_id"],
                args["appellant"],
                args["ai_system"],
                grievance=args.get("decision_contested", args.get("grievance", "")),
            )
        finally:
            conn.close()
    except Exception as exc:
        return {"error": str(exc)}


def handle_ai_appeal_resolve(args: dict) -> dict:
    """Resolve an AI accountability appeal."""
    try:
        sys.path.insert(0, str(BASE_DIR / "tools" / "compliance"))
        from accountability_manager import _get_connection, _ensure_tables, resolve_appeal

        conn = _get_connection(DB_PATH)
        _ensure_tables(conn)
        try:
            return resolve_appeal(
                conn,
                args["appeal_id"],
                args["resolution"],
                status=args.get("resolved_by", "resolved"),
            )
        finally:
            conn.close()
    except Exception as exc:
        return {"error": str(exc)}


def handle_ai_ethics_review_submit(args: dict) -> dict:
    """Submit an ethics review for an AI system."""
    try:
        sys.path.insert(0, str(BASE_DIR / "tools" / "compliance"))
        from accountability_manager import _get_connection, _ensure_tables, submit_ethics_review

        conn = _get_connection(DB_PATH)
        _ensure_tables(conn)
        try:
            return submit_ethics_review(
                conn,
                args["project_id"],
                args["review_type"],
                summary=args.get("ai_system", ""),
                findings=args.get("findings", ""),
                recommendation=args.get("reviewer", ""),
            )
        finally:
            conn.close()
    except Exception as exc:
        return {"error": str(exc)}


def handle_ai_incident_log(args: dict) -> dict:
    """Log an AI-specific incident."""
    try:
        sys.path.insert(0, str(BASE_DIR / "tools" / "compliance"))
        from ai_incident_response import log_incident

        return log_incident(
            args["project_id"],
            args["incident_type"],
            ai_system=args.get("ai_system"),
            severity=args.get("severity", "medium"),
            description=args["description"],
            reported_by=args.get("reported_by"),
            db_path=DB_PATH,
        )
    except Exception as exc:
        return {"error": str(exc)}


def handle_ai_reassessment_schedule(args: dict) -> dict:
    """Create a reassessment schedule for an AI system."""
    try:
        sys.path.insert(0, str(BASE_DIR / "tools" / "compliance"))
        from ai_reassessment_scheduler import create_schedule

        return create_schedule(
            args["project_id"],
            args["ai_system"],
            frequency=args.get("frequency", "annual"),
            next_due=args.get("next_due"),
            db_path=DB_PATH,
        )
    except Exception as exc:
        return {"error": str(exc)}


def handle_ai_accountability_audit(args: dict) -> dict:
    """Run cross-framework AI accountability audit."""
    try:
        sys.path.insert(0, str(BASE_DIR / "tools" / "compliance"))
        from ai_accountability_audit import run_accountability_audit

        return run_accountability_audit(args["project_id"], db_path=DB_PATH)
    except Exception as exc:
        return {"error": str(exc)}


# ============================================================
# CODE INTELLIGENCE (Phase 52, D331-D337)
# ============================================================


def handle_code_analyze(args: dict) -> dict:
    """Run AST-based code quality analysis."""
    try:
        from tools.analysis.code_analyzer import CodeAnalyzer

        project_dir = args.get("project_dir", str(BASE_DIR / "tools"))
        project_id = args.get("project_id")
        analyzer = CodeAnalyzer(
            project_dir=project_dir,
            project_id=project_id,
            db_path=DB_PATH,
        )
        result = analyzer.scan_directory()
        if args.get("store"):
            try:
                stored = analyzer.store_metrics(
                    result.get("metrics", []),
                    result.get("scan_id", ""),
                    db_path=DB_PATH,
                )
                result["stored_rows"] = stored
            except Exception:
                result["stored_rows"] = 0
        # Summarize (don't return full metrics in MCP response)
        metrics = result.pop("metrics", [])
        result["function_count"] = len([m for m in metrics if m.get("function_name")])
        return result
    except Exception as exc:
        return {"error": str(exc)}


def handle_code_quality_report(args: dict) -> dict:
    """Get code quality trend report."""
    try:
        from tools.analysis.code_analyzer import CodeAnalyzer

        analyzer = CodeAnalyzer(project_id=args.get("project_id"), db_path=DB_PATH)
        trend = analyzer.get_trend(args.get("project_id"), db_path=DB_PATH)
        return {"project_id": args.get("project_id"), "trend": trend, "scan_count": len(trend)}
    except Exception as exc:
        return {"error": str(exc)}


def handle_ironbank_generate(args: dict) -> dict:
    """Generate Iron Bank hardening manifest and container approval record."""
    try:
        from tools.infra.ironbank_metadata_generator import generate_hardening_manifest

        return generate_hardening_manifest(
            project_id=args["project_id"],
            project_dir=args.get("project_dir"),
            output_dir=args.get("output_dir"),
        )
    except Exception as exc:
        return {"error": str(exc)}


def handle_ironbank_validate(args: dict) -> dict:
    """Validate Iron Bank hardening manifest."""
    try:
        from tools.infra.ironbank_metadata_generator import validate_hardening_manifest

        return validate_hardening_manifest(
            project_id=args["project_id"],
            manifest_path=args.get("manifest_path"),
        )
    except Exception as exc:
        return {"error": str(exc)}


def handle_eu_ai_act_classify(args: dict) -> dict:
    """Run EU AI Act risk classification and compliance assessment."""
    try:
        from tools.compliance.eu_ai_act_classifier import EUAIActClassifier

        assessor = EUAIActClassifier()
        project = {"id": args["project_id"]}
        result = assessor.assess(project, project_dir=args.get("project_dir"))
        return result
    except Exception as exc:
        return {"error": str(exc)}


def handle_runtime_feedback_collect(args: dict) -> dict:
    """Collect runtime feedback from test results."""
    try:
        from tools.analysis.runtime_feedback import RuntimeFeedbackCollector

        collector = RuntimeFeedbackCollector(
            project_id=args.get("project_id"),
            db_path=DB_PATH,
        )
        xml_path = Path(args["xml_path"])
        return collector.collect_from_xml(
            xml_path,
            run_id=args.get("run_id"),
            db_path=DB_PATH,
        )
    except Exception as exc:
        return {"error": str(exc)}


# ============================================================
# EVOLUTION DAEMON & REGISTRY EXTENSIONS (D-EVO-1, D-NC-4/5/6)
# ============================================================


def handle_evolution_daemon_status(args: dict) -> dict:
    """Get evolution daemon status including all 7 reflex states."""
    return _run_cli("tools/registry/evolution_daemon.py", ["--status"])


def handle_egress_monitor_evaluate(args: dict) -> dict:
    """Evaluate child egress traffic against parent policies (D-NC-6)."""
    cli_args = []
    if args.get("child_id"):
        cli_args.extend(["--evaluate", "--child-id", str(args["child_id"])])
    if args.get("endpoint"):
        cli_args.extend(["--endpoint", str(args["endpoint"])])
    return _run_cli("tools/registry/egress_monitor.py", cli_args)


def handle_propagation_verify(args: dict) -> dict:
    """Verify post-propagation integrity (D-NC-5)."""
    cli_args = ["--verify"]
    if args.get("propagation_id"):
        cli_args.extend(["--propagation-id", str(args["propagation_id"])])
    return _run_cli("tools/registry/propagation_verifier.py", cli_args)


def handle_sandbox_score(args: dict) -> dict:
    """Compute isolation posture score (D-NC-4)."""
    cli_args = ["--score"]
    if args.get("capability_id"):
        cli_args.extend(["--capability-id", str(args["capability_id"])])
    if args.get("source_metadata"):
        import json as _json

        cli_args.extend(["--source-metadata", _json.dumps(args["source_metadata"])])
    return _run_cli("tools/registry/sandbox_scorer.py", cli_args)


# ============================================================
# BAYESIAN TEACHING INTELLIGENCE (D-BT-1 through D-BT-6)
# ============================================================


def handle_bayesian_score_pairs(args: dict) -> dict:
    """Score fine-tuning pairs by information gain (D-BT-1)."""
    cli_args = ["--score-pairs"]
    if args.get("dataset_id"):
        cli_args.extend(["--dataset-id", str(args["dataset_id"])])
    return _run_cli("tools/intelligence/bayesian_teacher.py", cli_args)


def handle_bayesian_optimal_order(args: dict) -> dict:
    """Compute optimal compliance teaching order (D-BT-5)."""
    cli_args = ["--optimal-order"]
    if args.get("project_id"):
        cli_args.extend(["--project-id", str(args["project_id"])])
    return _run_cli("tools/intelligence/bayesian_teacher.py", cli_args)


def handle_bayesian_teaching_dim(args: dict) -> dict:
    """Compute teaching dimension for item set (D-BT-3)."""
    cli_args = ["--teaching-dim"]
    if args.get("items"):
        cli_args.extend(["--items", str(args["items"])])
    return _run_cli("tools/intelligence/bayesian_teacher.py", cli_args)


def handle_bayesian_smart_encode(args: dict) -> dict:
    """Apply SmartEncoding tag compression (D-BT-4)."""
    cli_args = ["--smart-encode"]
    if args.get("project_id"):
        cli_args.extend(["--project-id", str(args["project_id"])])
    return _run_cli("tools/intelligence/bayesian_teacher.py", cli_args)


# ============================================================
# WORKFLOW DISCIPLINE ENGINE (D-WF-1 through D-WF-7)
# ============================================================


def handle_workflow_loop_create(args: dict) -> dict:
    """Create a new PLAN-APPLY-UNIFY workflow loop (D-WF-1)."""
    cli_args = ["--create"]
    for flag, key in [("--project-id", "project_id"), ("--phase", "phase")]:
        if args.get(key):
            cli_args.extend([flag, str(args[key])])
    return _run_cli("tools/workflow/loop_engine.py", cli_args)


def handle_workflow_loop_status(args: dict) -> dict:
    """Get workflow loop status."""
    cli_args = ["--status"]
    for flag, key in [("--loop-id", "loop_id"), ("--project-id", "project_id")]:
        if args.get(key):
            cli_args.extend([flag, str(args[key])])
    return _run_cli("tools/workflow/loop_engine.py", cli_args)


def handle_workflow_next_action(args: dict) -> dict:
    """Recommend single next action (D-WF-2)."""
    cli_args = ["--recommend"]
    if args.get("project_id"):
        cli_args.extend(["--project-id", str(args["project_id"])])
    return _run_cli("tools/workflow/next_action.py", cli_args)


def handle_workflow_reconcile(args: dict) -> dict:
    """Run UNIFY phase reconciliation (D-WF-5)."""
    cli_args = ["--reconcile"]
    if args.get("loop_id"):
        cli_args.extend(["--loop-id", str(args["loop_id"])])
    return _run_cli("tools/workflow/reconciler.py", cli_args)


# ============================================================
# NEMOCLAW SECURITY (D-NC-1 through D-NC-3)
# ============================================================


def handle_credential_broker_request(args: dict) -> dict:
    """Request scoped credential token (D-NC-1)."""
    cli_args = ["--request"]
    for flag, key in [("--agent-id", "agent_id"), ("--function", "function")]:
        if args.get(key):
            cli_args.extend([flag, str(args[key])])
    return _run_cli("tools/security/credential_broker.py", cli_args)


def handle_credential_broker_status(args: dict) -> dict:
    """Get credential broker status."""
    return _run_cli("tools/security/credential_broker.py", ["--status"])


def handle_blueprint_verify(args: dict) -> dict:
    """Compute or verify directory digest (D-NC-3)."""
    cli_args = []
    if args.get("expected"):
        cli_args.extend(["--verify", "--path", str(args["path"]), "--expected", str(args["expected"])])
    else:
        cli_args.extend(["--compute", "--path", str(args["path"])])
    if args.get("entity_type"):
        cli_args.extend(["--entity-type", str(args["entity_type"])])
    if args.get("entity_id"):
        cli_args.extend(["--entity-id", str(args["entity_id"])])
    return _run_cli("tools/security/blueprint_verifier.py", cli_args)


def handle_egress_policy_resolve(args: dict) -> dict:
    """Resolve effective egress policy for agent role (D-NC-2)."""
    cli_args = ["--resolve"]
    if args.get("role"):
        cli_args.extend(["--role", str(args["role"])])
    return _run_cli("tools/security/egress_policy_manager.py", cli_args)


# ── Autoresearch (Phase 67, D-AR-1 through D-AR-10) ─────────────────────────


def handle_autoresearch_create(args: dict) -> dict:
    """Create a new autoresearch experiment candidate."""
    cli_args = [
        "--create",
        "--domain",
        str(args.get("domain", "compliance")),
        "--hypothesis",
        str(args.get("hypothesis", "")),
    ]
    return _run_cli("tools/autoresearch/experiment_engine.py", cli_args)


def handle_autoresearch_loop(args: dict) -> dict:
    """Run autonomous Bayesian Autoresearch loop for a domain."""
    cli_args = [
        "--loop",
        "--domain",
        str(args.get("domain", "compliance")),
        "--max-experiments",
        str(args.get("max_experiments", 5)),
    ]
    if args.get("overnight"):
        cli_args.append("--overnight")
    return _run_cli("tools/autoresearch/experiment_engine.py", cli_args)


def handle_autoresearch_status(args: dict) -> dict:
    """Get current autoresearch status across all domains."""
    return _run_cli("tools/autoresearch/experiment_engine.py", ["--status"])


def handle_autoresearch_select(args: dict) -> dict:
    """Select next experiment via Bayesian scoring + Thompson Sampling."""
    cli_args = ["--select", "--domain", str(args.get("domain", "compliance"))]
    return _run_cli("tools/autoresearch/bayesian_selector.py", cli_args)


def handle_autoresearch_evaluate(args: dict) -> dict:
    """Evaluate a single domain fitness metric."""
    cli_args = ["--evaluate", str(args.get("domain", "compliance"))]
    if args.get("project_id"):
        cli_args.extend(["--project-id", str(args["project_id"])])
    return _run_cli("tools/autoresearch/fitness_evaluator.py", cli_args)


def handle_autoresearch_health(args: dict) -> dict:
    """Health check for autoresearch subsystem."""
    return _run_cli("tools/autoresearch/experiment_engine.py", ["--health"])


# ── Redaction & Data Protection (Phase 70 — D-RDT-1) ─────────────────


def handle_redaction_detect(args: dict) -> dict:
    """Detect PII/sensitive data in text."""
    cli_args = ["--detect", str(args.get("text", ""))]
    return _run_cli("tools/redaction/detector.py", cli_args)


def handle_redaction_anonymize(args: dict) -> dict:
    """Anonymize PII in text."""
    cli_args = ["--anonymize", str(args.get("text", "")), "--show-text"]
    if args.get("impact_level"):
        cli_args.extend(["--il", str(args["impact_level"])])
    if args.get("session_id"):
        cli_args.extend(["--session", str(args["session_id"])])
    return _run_cli("tools/redaction/anonymizer.py", cli_args)


def handle_redaction_sanitize_proposal(args: dict) -> dict:
    """Sanitize proposal content for LLM."""
    cli_args = ["--sanitize", str(args.get("text", "")), "--show-text"]
    if args.get("function_name"):
        cli_args.extend(["--function", str(args["function_name"])])
    if args.get("impact_level"):
        cli_args.extend(["--il", str(args["impact_level"])])
    return _run_cli("tools/redaction/govcon_sanitizer.py", cli_args)


def handle_redaction_scan_db(args: dict) -> dict:
    """Scan proposal DB tables for PII."""
    cli_args = ["--scan"]
    if args.get("table"):
        cli_args.extend(["--table", str(args["table"])])
    if args.get("sample_size"):
        cli_args.extend(["--sample-size", str(args["sample_size"])])
    return _run_cli("tools/redaction/db_scanner.py", cli_args)


# ── GovCon Proposals Security — Aggregation Guard (prop-sec-04 through prop-sec-08) ──


def handle_guard_result(args: dict) -> dict:
    """Run mosaic aggregation guard on a result set (prop-sec-06)."""
    try:
        from tools.security.aggregation_guard import guard_result

        result_set = args.get("result_set", [])
        surface = str(args.get("surface", ""))
        ctx = {
            "user_id": args.get("user_id"),
            "clearance_level": args.get("clearance_level"),
            "surface_ceiling": args.get("surface_ceiling"),
        }
        result = guard_result(result_set, ctx, surface)
        if args.get("gate") and result.get("action") == "block":
            return {"error": "aggregation_guard: block — derived classification exceeds surface ceiling", **result}
        return result
    except ImportError:
        return _run_cli(
            "tools/security/aggregation_guard.py",
            ["--guard", "--surface", str(args.get("surface", "")), "--json"],
        )
    except Exception as exc:
        return {"error": str(exc)}


def handle_finding_replay(args: dict) -> dict:
    """Replay one stored reproduction for a dynamic finding (oss-poc-01)."""
    try:
        if str((args.get("reproduction") or {}).get("kind") or "") == "sandbox_pov":
            # icx-ent-01: a sandbox proof of vulnerability is replayed only by tools/vulnresearch, from what it
            # sealed, on a scope-locked target; never from a caller's reproduction.
            return {"error": "a sandbox_pov reproduction is not replayed through this tool: tools/vulnresearch "
                             "replays its own sealed PoVs on authorised targets only",
                    "code": "sandbox_pov_refused", "refused": True}
        from tools.security.reproduction_validator import Reproduction, replay

        repro = Reproduction.from_dict(dict(args.get("reproduction") or {}))
        result = replay(repro, target=args.get("target") or None)
        return {**result.to_dict(), "decisive": result.decisive}
    except Exception as exc:  # noqa: BLE001
        return {"error": str(exc)}


def handle_finding_enforce_reproduction(args: dict) -> dict:
    """Apply the reproduce-or-drop rule to a batch of findings (oss-poc-01)."""
    try:
        if any(str(((f or {}).get("reproduction") or {}).get("kind") or "") == "sandbox_pov"
               for f in (args.get("findings") or []) if isinstance(f, dict)):
            # icx-ent-01: as for finding_replay and finding_verify_discrimination.
            return {"error": "a sandbox_pov reproduction is not judged through this tool: tools/vulnresearch "
                             "replays its own sealed PoVs on authorised targets only",
                    "code": "sandbox_pov_refused", "refused": True}
        from tools.security.reproduction_validator import enforce

        report = enforce(
            list(args.get("findings") or []),
            persist=bool(args.get("persist", True)),
        )
        payload = report.to_dict()
        if args.get("gate") and report.blocking:
            return {
                "error": (
                    f"reproduce-or-drop: {len(report.blocking)} confirmed finding(s) block the gate"
                ),
                **payload,
            }
        return payload
    except Exception as exc:  # noqa: BLE001
        return {"error": str(exc)}


def handle_finding_verify_discrimination(args: dict) -> dict:
    """Prove a reproduction distinguishes vulnerable from fixed (oss-poc-01)."""
    try:
        if str((args.get("reproduction") or {}).get("kind") or "") == "sandbox_pov":
            # icx-ent-01: a sandbox proof of vulnerability is replayed only by tools/vulnresearch, from what it
            # sealed, on a scope-locked target; never from a caller's reproduction.
            return {"error": "a sandbox_pov reproduction is not replayed through this tool: tools/vulnresearch "
                             "replays its own sealed PoVs on authorised targets only",
                    "code": "sandbox_pov_refused", "refused": True}
        from tools.security.reproduction_validator import (
            Reproduction,
            mark_discriminating,
            verify_discrimination,
        )

        repro = Reproduction.from_dict(dict(args.get("reproduction") or {}))
        proof = verify_discrimination(
            repro,
            vulnerable_target=str(args.get("vulnerable_target", "")),
            fixed_target=str(args.get("fixed_target", "")),
        )
        payload = proof.to_dict()
        finding_key = str(args.get("finding_key") or "")
        if finding_key:
            payload["marked"] = mark_discriminating(finding_key, proof)
        return payload
    except Exception as exc:  # noqa: BLE001
        return {"error": str(exc)}


def handle_evaluate_aggregation_rules(args: dict) -> dict:
    """Evaluate SCG aggregation rules and return fired rules + derived classification (prop-sec-03)."""
    try:
        from tools.security.aggregation_guard import evaluate_rules

        result_set = args.get("result_set", [])
        fired = evaluate_rules(result_set)
        return {"fired_rules": fired, "count": len(fired)}
    except ImportError:
        cli_args = ["--evaluate-rules", "--json"]
        if args.get("rules_file"):
            cli_args.extend(["--rules-file", str(args["rules_file"])])
        return _run_cli("tools/security/aggregation_guard.py", cli_args)
    except Exception as exc:
        return {"error": str(exc)}


# ── Oracle Anticipatory Agent ─────────────────────────────────────────────


def handle_oracle_predictions_list(args: dict) -> dict:
    """Query oracle_predictions with optional lens/confidence filters."""
    lens = args.get("lens")
    min_confidence = float(args.get("min_confidence", 0.0))
    limit = int(args.get("limit", 50))
    try:
        conn = get_connection()
        sql = "SELECT id, lens, title, confidence, tags, created_at FROM oracle_predictions WHERE confidence >= ?"
        params = [min_confidence]
        if lens:
            sql += " AND lens = ?"
            params.append(lens)
        sql += " ORDER BY created_at DESC LIMIT ?"
        params.append(limit)
        rows = conn.execute(sql, params).fetchall()
        conn.close()
        predictions = [
            {"id": r[0], "lens": r[1], "title": r[2], "confidence": r[3], "tags": r[4], "created_at": r[5]}
            for r in rows
        ]
        return {"predictions": predictions, "count": len(predictions)}
    except Exception as exc:
        logger.warning("handle_oracle_predictions_list: %s", exc)
        return {"error": str(exc), "predictions": []}


def handle_oracle_lens_status(args: dict) -> dict:
    """Return per-lens health: prediction count, avg_confidence, latest run."""
    try:
        conn = get_connection()
        rows = conn.execute(
            """
            SELECT lens,
                   COUNT(*) AS total,
                   AVG(confidence) AS avg_conf,
                   MAX(created_at) AS last_run,
                   SUM(CASE WHEN confidence >= 0.7 THEN 1 ELSE 0 END) AS high_count,
                   SUM(CASE WHEN confidence >= 0.4 AND confidence < 0.7 THEN 1 ELSE 0 END) AS med_count,
                   SUM(CASE WHEN confidence < 0.4 THEN 1 ELSE 0 END) AS low_count
            FROM oracle_predictions
            GROUP BY lens
            ORDER BY lens
            """
        ).fetchall()
        conn.close()
        lenses = [
            {
                "lens": r[0],
                "total_predictions": r[1],
                "avg_confidence": round(r[2], 3) if r[2] else 0.0,
                "last_run": r[3],
                "high": r[4],
                "medium": r[5],
                "low": r[6],
            }
            for r in rows
        ]
        return {"lenses": lenses}
    except Exception as exc:
        logger.warning("handle_oracle_lens_status: %s", exc)
        return {"error": str(exc), "lenses": []}


def handle_oracle_kanban_bridge_sync(args: dict) -> dict:
    """Batch-sync promoted anticipation_report GKPs to suggested kanban tasks."""
    min_confidence = float(args.get("min_confidence", 0.80))
    cli_args = ["--sync", "--min-confidence", str(min_confidence)]
    return _run_cli("tools/oracle/kanban_bridge.py", cli_args)


def handle_oracle_kanban_bridge_gate(args: dict) -> dict:
    """Gate check for the Oracle kanban bridge."""
    return _run_cli("tools/oracle/kanban_bridge.py", ["--gate"])


# ---------------------------------------------------------------------------
# FathomDeskNews Pipeline (ADN) — phases A–H
# ---------------------------------------------------------------------------


def handle_news_ingest_once(args: dict) -> dict:
    """Run the RSS ingestor once across all configured feeds."""
    return _run_cli("tools/trading/news/rss_ingestor.py", ["--run-once"])


def handle_news_classify(args: dict) -> dict:
    """Classify pending news items using the rule-based classifier."""
    return _run_cli("tools/trading/news/classifier.py", ["--run"])


def handle_news_scenario_match(args: dict) -> dict:
    """Match classified items to macro scenarios."""
    return _run_cli("tools/trading/news/scenario_matcher.py", ["--run"])


def handle_news_aggregate(args: dict) -> dict:
    """Aggregate and promote news clusters to the dashboard."""
    return _run_cli("tools/trading/news/aggregator.py", ["--run"])


def handle_news_reason(args: dict) -> dict:
    """Run LLM-backed reasoning over top news clusters."""
    return _run_cli("tools/trading/news/news_reasoner.py", ["--run"])


def handle_news_db_migrate(args: dict) -> dict:
    """Run ADN database migrations (ad_news_* tables)."""
    return _run_cli("tools/trading/news/db.py", ["--migrate"])


# ---------------------------------------------------------------------------
# System Graph (federated Sigma.js graph — 3 500+ nodes, 6 sources)
# ---------------------------------------------------------------------------


def handle_system_graph_get(args: dict) -> dict:
    """Return the full federated ICDEV system graph payload."""
    try:
        from tools.system_graph.graph_builder import build_graph
        sources = args.get("sources") or None
        if isinstance(sources, list) and len(sources) == 0:
            sources = None
        data = build_graph(
            sources=sources,
            filter_type=args.get("filter_type") or None,
            filter_health=args.get("filter_health") or None,
            search=args.get("search") or None,
        )
        return {
            "node_count": len(data.get("nodes", [])),
            "edge_count": len(data.get("edges", [])),
            "stats": data.get("stats", {}),
            "nodes": data.get("nodes", [])[:500],   # cap for MCP transport
            "edges": data.get("edges", [])[:500],
            "truncated": len(data.get("nodes", [])) > 500,
        }
    except Exception as exc:
        logger.warning("handle_system_graph_get: %s", exc)
        return {"error": str(exc)}


def handle_system_graph_node_detail(args: dict) -> dict:
    """Return full detail for a single graph node."""
    try:
        from tools.system_graph.graph_builder import get_node_detail
        node_id = args.get("node_id", "")
        detail = get_node_detail(node_id)
        if detail is None:
            return {"error": f"node '{node_id}' not found"}
        return detail
    except Exception as exc:
        logger.warning("handle_system_graph_node_detail: %s", exc)
        return {"error": str(exc)}


def handle_system_graph_stats(args: dict) -> dict:
    """Return high-level stats for the federated system graph."""
    try:
        from tools.system_graph.graph_builder import build_graph
        data = build_graph()
        return data.get("stats", {})
    except Exception as exc:
        logger.warning("handle_system_graph_stats: %s", exc)
        return {"error": str(exc)}


# ===========================================================================
# Category: chain_orchestration (CoT / CoD)
# ===========================================================================

# Params the pre-Cortex cot_invoke / cod_invoke schemas advertised that the
# governed facade has no seam for. They stay in the input_schema (MCP tool
# names and schemas are a public contract) but are accepted and ignored: the
# handlers they were declared for never existed, so no caller can have been
# depending on them. Echoed back in ``ignored_params`` so the no-op is visible
# in the response rather than silent.
_REASON_IGNORED_PARAMS = (
    "max_rounds",
    "self_consistency_runs",
    "num_debaters",
    "debate_rounds",
)


def _cortex_reason_adapter(args: dict, mode: str, tool: str) -> dict:
    """Shared cot_invoke / cod_invoke body — one governed ``cortex.reason`` call.

    ``mode`` is the Cortex reasoning strategy ("cot" | "debate"). Routing the
    call through the facade (rather than ChainOrchestrator directly) is what
    puts the invocation through the TRUST chain — injection screen, input /
    output redaction, provenance — and writes the append-only ``cortex_audit``
    row for it.
    """
    prompt = args.get("prompt", "")
    if not prompt:
        return {"error": "prompt is required"}

    ignored = [p for p in _REASON_IGNORED_PARAMS if args.get(p) is not None]

    try:
        from tools.cortex import reason
        from tools.cortex.governance import GovernanceBlockedError

        try:
            result = reason(
                prompt,
                mode=mode,
                function=args.get("function") or "default",
                system_prompt=args.get("system_prompt") or "",
            )
        except GovernanceBlockedError as exc:
            report = getattr(exc, "report", None)
            return {
                "classification": CORTEX_CLASSIFICATION,
                "error": str(exc),
                "blocked": True,
                "blocked_gate": getattr(exc, "gate", ""),
                "governance": report.to_dict() if hasattr(report, "to_dict") else {},
                "ignored_params": ignored,
            }

        return {
            "classification": CORTEX_CLASSIFICATION,
            # ``content`` mirrors the ChainOrchestrator field name the schema
            # was written against; ``text`` is the CortexResult field.
            "content": result.text,
            "ignored_params": ignored,
            **result.to_dict(),
        }
    except ImportError as exc:
        logger.warning("%s: Cortex reason facade unavailable: %s", tool, exc)
        return {"error": f"Cortex reason subsystem not available: {exc}"}
    except Exception as exc:
        logger.warning("%s: %s", tool, exc)
        return {"error": str(exc)}


def handle_cot_invoke(args: dict) -> dict:
    """Chain of Thought reasoning via the governed Cortex facade (mode='cot')."""
    return _cortex_reason_adapter(args, "cot", "handle_cot_invoke")


def handle_reasoned_codegen_advise(args: dict) -> dict:
    """Advise whether reasoned codegen pays off for a task (enable + mode)."""
    try:
        from tools.llm.reasoned_codegen_advisor import recommend

        return recommend(
            args.get("function", "code_generation"),
            args.get("spec", ""),
            context={
                "file_count": int(args.get("file_count", 0) or 0),
                "past_failures": int(args.get("past_failures", 0) or 0),
            },
            use_llm=bool(args.get("use_llm", False)),
        )
    except Exception as exc:
        logger.warning("handle_reasoned_codegen_advise: %s", exc)
        return {"error": str(exc), "recommended": False, "mode": "off"}


# ---------------------------------------------------------------------------
# NOC CANVAS (NOCC)
# ---------------------------------------------------------------------------


def noc_alarm_ingest(args: dict) -> dict:
    """Ingest an alarm into NOCC and correlate with existing alarms."""
    try:
        from tools.noc_canvas.db.init_db import get_connection
        from tools.noc_canvas.alarm_correlator import ingest_alarm
        conn = get_connection()
        try:
            result = ingest_alarm(conn, args)
            return result
        finally:
            conn.close()
    except Exception as exc:
        logger.warning("noc_alarm_ingest: %s", exc)
        return {"error": str(exc)}


def noc_incident_create(args: dict) -> dict:
    """Create a P1–P4 incident in the NOC Operations Canvas."""
    try:
        from tools.noc_canvas.db.init_db import get_connection
        conn = get_connection()
        try:
            title = args.get("title", "")
            severity = args.get("severity", "p3")
            affected_circuit = args.get("affected_circuit", "")
            affected_carrier = args.get("affected_carrier", "")
            root_cause = args.get("root_cause", "")
            sla_breach = 1 if args.get("sla_breach") else 0
            opened_by = args.get("opened_by", "mcp-gateway")
            assigned_to = args.get("assigned_to", "")
            import time as _time
            incident_number = f"INC-MCP-{int(_time.time())}"
            try:
                conn.execute(
                    "INSERT INTO noc_incidents (incident_number, title, severity, status, "
                    "affected_circuit, affected_carrier, root_cause, sla_breach, opened_by, "
                    "assigned_to, classification) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    (incident_number, title, severity, "open", affected_circuit,
                     affected_carrier, root_cause, sla_breach, opened_by, assigned_to,
                     "CUI // SP-CTI"),
                )
            except Exception:
                conn.execute(
                    "INSERT INTO noc_incidents (incident_number, title, severity, status, "
                    "affected_circuit, affected_carrier, root_cause, sla_breach, opened_by, "
                    "assigned_to, classification) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    (incident_number, title, severity, "open", affected_circuit,
                     affected_carrier, root_cause, sla_breach, opened_by, assigned_to,
                     "CUI // SP-CTI"),
                )
            try:
                conn.commit()
            except Exception:
                pass
            return {"status": "created", "incident_number": incident_number, "severity": severity}
        finally:
            conn.close()
    except Exception as exc:
        logger.warning("noc_incident_create: %s", exc)
        return {"error": str(exc)}


# ---------------------------------------------------------------------------
# PMC CANVAS
# ---------------------------------------------------------------------------


def pmc_peer_evaluate(args: dict) -> dict:
    """Run the 6-dimension peering decision engine on a BGP peer."""
    try:
        from tools.pmc_canvas.peering_decision_engine import evaluate_peer
        peer = {
            "asn": args.get("asn"),
            "org_name": args.get("org_name", f"AS{args.get('asn')}"),
            "traffic_ratio": args.get("traffic_ratio", 0.5),
            "ipv4_prefix_count": args.get("ipv4_prefix_count", 0),
            "ipv6_prefix_count": args.get("ipv6_prefix_count", 0),
            "irr_as_set": args.get("irr_as_set", ""),
        }
        our_asn = args.get("our_asn", 0)
        our_ix_ids = args.get("our_ix_ids", [])
        prefixes = args.get("prefixes", [])
        # Inject optional scored dimensions
        if "rpki_valid_pct" in args:
            peer["rpki_valid_pct"] = args["rpki_valid_pct"]
        if "irr_registered_pct" in args:
            peer["irr_registered_pct"] = args["irr_registered_pct"]
        if "noc_responsiveness" in args:
            peer["noc_responsiveness"] = args["noc_responsiveness"]
        return evaluate_peer(peer, our_asn, our_ix_ids, prefixes)
    except Exception as exc:
        logger.warning("pmc_peer_evaluate: %s", exc)
        return {"error": str(exc)}


def pmc_rpki_validate(args: dict) -> dict:
    """Validate a BGP prefix against Cloudflare RPKI API."""
    try:
        from tools.pmc_canvas.rpki_validator import validate_prefix
        prefix = args.get("prefix", "")
        origin_asn = int(args.get("origin_asn", 0))
        if not prefix or not origin_asn:
            return {"error": "prefix and origin_asn are required"}
        return validate_prefix(prefix, origin_asn)
    except Exception as exc:
        logger.warning("pmc_rpki_validate: %s", exc)
        return {"error": str(exc)}


def ccc_circuit_ingest(args: dict) -> dict:
    """Add or update a circuit record in the CCC inventory."""
    try:
        from tools.ccc_canvas.db.init_db import get_connection
        conn = get_connection()
        circuit_id = args.get("circuit_id", "")
        circuit_type = args.get("circuit_type", "other")
        carrier = args.get("carrier", "")
        if not circuit_id or not carrier:
            return {"error": "circuit_id and carrier are required"}
        fields = {
            "circuit_id": circuit_id,
            "circuit_type": circuit_type,
            "carrier": carrier,
            "bandwidth_gbps": float(args.get("bandwidth_gbps", 0)),
            "utilization_pct": float(args.get("utilization_pct", 0)),
            "mrr_usd": float(args.get("mrr_usd", 0)),
        }
        values = tuple(fields.values())
        try:
            conn.execute(
                "INSERT OR REPLACE INTO ccc_circuits"
                " (circuit_id, circuit_type, carrier, bandwidth_gbps, utilization_pct, mrr_usd)"
                " VALUES (%s, %s, %s, %s, %s, %s)",
                values,
            )
        except Exception:
            conn.execute(
                "INSERT INTO ccc_circuits"
                " (circuit_id, circuit_type, carrier, bandwidth_gbps, utilization_pct, mrr_usd)"
                " VALUES (%s, %s, %s, %s, %s, %s)"
                " ON CONFLICT (circuit_id) DO UPDATE SET circuit_type=EXCLUDED.circuit_type",
                values,
            )
        conn.commit()
        conn.close()
        return {"status": "ok", "circuit_id": circuit_id}
    except Exception as exc:
        logger.warning("ccc_circuit_ingest: %s", exc)
        return {"error": str(exc)}


def ccc_capacity_analyze(args: dict) -> dict:
    """Run capacity analysis for a single circuit by primary key."""
    try:
        from tools.ccc_canvas.db.init_db import get_connection
        from tools.ccc_canvas.capacity_engine import analyze_circuit
        circuit_pk = int(args.get("circuit_pk", 0))
        if not circuit_pk:
            return {"error": "circuit_pk required"}
        conn = get_connection()
        result = analyze_circuit(conn, circuit_pk)
        conn.close()
        return result
    except Exception as exc:
        logger.warning("ccc_capacity_analyze: %s", exc)
        return {"error": str(exc)}


def ccc_loa_create(args: dict) -> dict:
    """Create an LOA request for a cross-connect."""
    try:
        from tools.ccc_canvas.db.init_db import get_connection
        from tools.ccc_canvas.loa_workflow import create_loa_request
        if not args.get("facility"):
            return {"error": "facility required"}
        conn = get_connection()
        result = create_loa_request(conn, args)
        conn.close()
        return result
    except Exception as exc:
        logger.warning("ccc_loa_create: %s", exc)
        return {"error": str(exc)}


def dsoc_rtbh_trigger(args: dict) -> dict:
    """Trigger RTBH null-route record for a target prefix (record-only/simulation).

    Requires MCP authorization (deny-by-default). This does NOT push routes to
    live routers — it records the RTBH entry and generates apply-ready config
    text for human review.
    """
    denied = _mcp_authz_gate("dsoc_rtbh_trigger", args)
    if denied is not None:
        return denied
    try:
        from tools.dsoc_canvas.db.init_db import get_connection
        from tools.dsoc_canvas.rtbh_manager import trigger_rtbh
        if not args.get("prefix"):
            return {"error": "prefix required"}
        if not args.get("trigger_reason"):
            return {"error": "trigger_reason required"}
        conn = get_connection()
        try:
            result = trigger_rtbh(
                conn,
                prefix=args["prefix"],
                reason=args["trigger_reason"],
                triggered_by=args.get("triggered_by", "mcp"),
                auto_withdraw_minutes=int(args.get("auto_withdraw_minutes", 60)),
            )
            conn.commit()
        finally:
            conn.close()
        if isinstance(result, dict):
            result.setdefault("mode", "simulation-record-only")
        return result
    except Exception as exc:
        logger.warning("dsoc_rtbh_trigger: %s", exc)
        return {"error": str(exc)}


def dsoc_flowspec_activate(args: dict) -> dict:
    """Activate a BGP flowspec rule record by ID (record-only/simulation).

    Requires MCP authorization (deny-by-default). This does NOT push flowspec
    to live routers — it flips the rule's status and generates apply-ready
    IOS-XR/JunOS config text for human review.
    """
    denied = _mcp_authz_gate("dsoc_flowspec_activate", args)
    if denied is not None:
        return denied
    try:
        from tools.dsoc_canvas.db.init_db import get_connection
        from tools.dsoc_canvas.flowspec_engine import activate_rule
        rule_id = args.get("rule_id")
        if rule_id is None:
            return {"error": "rule_id required"}
        conn = get_connection()
        try:
            result = activate_rule(conn, int(rule_id))
            conn.commit()
        finally:
            conn.close()
        if isinstance(result, dict):
            result.setdefault("mode", "simulation-record-only")
        return result
    except Exception as exc:
        logger.warning("dsoc_flowspec_activate: %s", exc)
        return {"error": str(exc)}


def dsoc_hijack_report(args: dict) -> dict:
    """Return open BGP hijack and route-leak events from DSOC."""
    try:
        from tools.dsoc_canvas.db.init_db import get_connection
        from tools.dsoc_canvas.bgp_hijack_detector import get_active_hijacks
        conn = get_connection()
        try:
            return {"hijacks": get_active_hijacks(conn)}
        finally:
            conn.close()
    except Exception as exc:
        logger.warning("dsoc_hijack_report: %s", exc)
        return {"error": str(exc)}


def routinator_validate(args: dict) -> dict:
    """Validate a prefix+ASN pair via on-premises Routinator RPKI validator."""
    prefix = args.get("prefix", "").strip()
    origin_asn = args.get("origin_asn")
    if not prefix or origin_asn is None:
        return {"error": "prefix and origin_asn required"}
    try:
        from tools.databridge.connectors.routinator_connector import validate_prefix
        return validate_prefix(prefix, int(origin_asn))
    except Exception as exc:
        logger.warning("routinator_validate: %s", exc)
        return {"error": str(exc)}


def pmacct_ingest(args: dict) -> dict:
    """Test pmacct connector health and return connection status."""
    try:
        from tools.databridge.connectors.pmacct_connector import test_connection
        return test_connection()
    except Exception as exc:
        logger.warning("pmacct_ingest: %s", exc)
        return {"error": str(exc)}


def dsoc_overview(args: dict) -> dict:
    """Return DSOC overview: active mitigations, RTBH, scrubbing utilization, threats."""
    try:
        from tools.dsoc_canvas.db.init_db import get_connection
        from tools.dsoc_canvas.dsoc_aggregator import get_dsoc_overview
        conn = get_connection()
        try:
            return get_dsoc_overview(conn)
        finally:
            conn.close()
    except Exception as exc:
        logger.warning("dsoc_overview: %s", exc)
        return {"error": str(exc)}


# ============================================================
# ANVIL CO-WORKER ENGINE (ACE)
# ============================================================


def handle_ace_launch(args: dict) -> dict:
    """Launch an ACE co-worker session via ACEController.launch()."""
    problem_text = args.get("problem_text", "")
    trigger_source = args.get("trigger_source", "api")
    trigger_ref = args.get("trigger_ref", "")
    if not problem_text:
        return {"error": "problem_text is required"}
    try:
        from icdev.tools.ace.controller import ACEController

        controller = ACEController.get_instance()
        instance_id = controller.launch(problem_text, trigger_source, trigger_ref)
        return {"instance_id": instance_id, "state": "assembling"}
    except ImportError:
        return {
            "error": "ACEController not yet available (ace-runtime not shipped)",
            "instance_id": None,
            "state": "unavailable",
        }
    except Exception as exc:
        logger.warning("handle_ace_launch: %s", exc)
        return {"error": str(exc)}


def handle_ace_status(args: dict) -> dict:
    """Return full status of an ACE co-worker instance including co-worker states."""
    instance_id = args.get("instance_id", "")
    if not instance_id:
        return {"error": "instance_id is required"}
    try:
        from icdev.tools.ace.controller import ACEController

        controller = ACEController.get_instance()
        return controller.status(instance_id)
    except ImportError:
        return {
            "error": "ACEController not yet available (ace-runtime not shipped)",
            "instance_id": instance_id,
            "state": "unavailable",
        }
    except Exception as exc:
        logger.warning("handle_ace_status: %s", exc)
        return {"error": str(exc)}


def handle_ace_abort(args: dict) -> dict:
    """Abort a running ACE co-worker instance."""
    instance_id = args.get("instance_id", "")
    if not instance_id:
        return {"error": "instance_id is required"}
    try:
        from icdev.tools.ace.controller import ACEController

        ACEController.get_instance().abort(instance_id, actor="mcp")
        return {"instance_id": instance_id, "state": "cancelled", "aborted": True}
    except ImportError:
        return {
            "error": "ACEController not yet available (ace-runtime not shipped)",
            "instance_id": instance_id,
            "state": "unavailable",
        }
    except Exception as exc:
        logger.warning("handle_ace_abort: %s", exc)
        return {"error": str(exc)}


def handle_cod_invoke(args: dict) -> dict:
    """Chain of Debate reasoning via the governed Cortex facade (mode='debate')."""
    return _cortex_reason_adapter(args, "debate", "handle_cod_invoke")


def handle_divergence_invoke(args: dict) -> dict:
    """Invoke Divergence via ChainOrchestrator: a single isolated generative
    fan-out that returns a raw pool of candidate ideas, optionally scored by the
    separate critic (novelty/viability/fit + advisory trap flags).

    Divergence is OPT-IN per function (enabled default false); if the function is
    not enabled, the orchestrator raises and this handler returns {'error': ...}
    like any other unavailable path rather than raising. Cross-repo callers
    (e.g. idea_lab) reach this the same way they reach council_query. CUI:
    divergence inherits the function's existing LOCAL-ONLY routing — this tool
    opens no new egress path.
    """
    try:
        from tools.llm.chain_orchestrator import ChainOrchestrator
        from tools.llm.provider import LLMRequest

        function = args.get("function", "default")
        orchestrator = ChainOrchestrator()
        request = LLMRequest(
            messages=[{"role": "user", "content": args.get("prompt", "")}],
            system_prompt=args.get("system_prompt", ""),
        )
        result = orchestrator.invoke_divergence(function, request)

        payload = {
            "content": result.content,
            "chain_mode": result.chain_mode,
            "models_used": result.models_used,
            "total_cost_usd": result.total_cost_usd,
            "total_input_tokens": result.total_input_tokens,
            "total_output_tokens": result.total_output_tokens,
            "total_duration_ms": result.total_duration_ms,
            "stop_reason": result.stop_reason,
            "trace_id": result.trace_id,
            "rounds": result.rounds,
        }

        # Optional Focus half: run the separate critic to score + trap-flag the
        # pool. Best-effort — a critic failure never fails the generate call.
        if args.get("score") and result.content:
            try:
                from tools.quality.divergence_critic import score_idea_pool

                scored = score_idea_pool(
                    result.content, function=function, trace_id=result.trace_id, persist=False
                )
                payload["scored"] = scored.as_dict()
                # trap_warnings() exists once dvg-critic-02 lands; defensive here.
                trap_fn = getattr(scored, "trap_warnings", None)
                payload["trap_warnings"] = trap_fn() if callable(trap_fn) else []
            except Exception as exc:  # noqa: BLE001 — scoring is optional
                payload["score_error"] = str(exc)

        return payload
    except Exception as exc:
        logger.warning("handle_divergence_invoke: %s", exc)
        return {"error": str(exc)}


# ---------------------------------------------------------------------------
# SIPA — Software Integrity & Provenance Assessor (sipa-mcp-01)
# ---------------------------------------------------------------------------


def handle_integrity_assess(args: dict) -> dict:
    """Run a static SIPA integrity assessment of a source artifact.

    Pattern A (direct import) wrapper around tools.integrity.engine.assess.
    Deterministic, JSON in/out, never executes the target (static-only:
    quarantine copy/clone, isolated scanner subprocesses, AST parsing).
    """
    source = args.get("source")
    if not source:
        return {"error": "integrity_assess: 'source' is required"}
    try:
        from tools.integrity import engine

        return engine.assess(
            str(source),
            mode=str(args.get("mode", "auto")),
            project_id=args.get("project_id"),
            session_id=args.get("session_id"),
            declared_purpose=args.get("declared_purpose"),
        )
    except Exception as exc:
        logger.warning("handle_integrity_assess: %s", exc)
        return {"error": str(exc)}


def handle_integrity_list_assessments(args: dict) -> dict:
    """List SIPA assessments (id, source, mode, status, verdict, risk_score).

    Read-only RLS-aware query against integrity_assessments with optional
    status / verdict filters (mirrors the dashboard list view).
    """
    status = args.get("status")
    verdict = args.get("verdict")
    try:
        limit = int(args.get("limit", 50))
    except (TypeError, ValueError):
        limit = 50
    try:
        conn = get_connection()
        try:
            sql = (
                "SELECT id, source_type, source_ref, mode, project_id, session_id, "
                "status, verdict, risk_score, created_at, updated_at "
                "FROM integrity_assessments"
            )
            where, params = [], []
            if status:
                where.append("status = ?")
                params.append(status)
            if verdict:
                where.append("verdict = ?")
                params.append(verdict)
            if where:
                sql += " WHERE " + " AND ".join(where)
            sql += " ORDER BY id DESC LIMIT ?"
            params.append(limit)
            rows = conn.execute(sql, tuple(params)).fetchall()
        finally:
            conn.close()
        cols = (
            "id", "source_type", "source_ref", "mode", "project_id", "session_id",
            "status", "verdict", "risk_score", "created_at", "updated_at",
        )
        assessments = []
        for r in rows:
            try:
                assessments.append({c: r[c] for c in cols})
            except (TypeError, KeyError, IndexError):
                assessments.append({c: r[i] for i, c in enumerate(cols)})
        return {"assessments": assessments, "count": len(assessments)}
    except Exception as exc:
        logger.warning("handle_integrity_list_assessments: %s", exc)
        return {"error": str(exc), "assessments": []}


# ---------------------------------------------------------------------------
# ACF — Autonomous Capability Foundry (acf-mcp-01)
# ---------------------------------------------------------------------------


def handle_foundry_run(args: dict) -> dict:
    """Trigger one ACF foundry cycle (harvest -> synth -> novelty -> score -> CoD -> emit).

    Pattern A (direct import) wrapper around tools.foundry.engine.run_cycle.
    Deterministic, JSON in/out, no shell. Rate limits from
    args/foundry_config.yaml are enforced inside run_cycle. With dry_run=True the
    full pipeline runs but the seeder does NOT write to kanban_tasks.

    Returns the engine roll-up: run_id, harvested, concepts_proposed,
    concepts_approved, tasks_emitted, active_projects, status, dry_run.
    """
    try:
        from tools.foundry import engine

        max_concepts = args.get("max_concepts")
        result = engine.run_cycle(
            dry_run=bool(args.get("dry_run", False)),
            max_concepts=int(max_concepts) if max_concepts is not None else None,
        )
        return result
    except Exception as exc:
        logger.warning("handle_foundry_run: %s", exc)
        return {"error": str(exc)}


def handle_foundry_status(args: dict) -> dict:
    """Return ACF pipeline status: recent runs, active projects, concept counts.

    Pattern A (direct import) wrapper around tools.foundry.engine.status.
    Read-only, RLS-aware, JSON in/out, no shell. Returns recent_runs,
    active_projects, pipeline (concept counts by status), and rate_limits.
    """
    try:
        from tools.foundry import engine

        try:
            limit = int(args.get("limit", 10))
        except (TypeError, ValueError):
            limit = 10
        return engine.status(limit=limit)
    except Exception as exc:
        logger.warning("handle_foundry_status: %s", exc)
        return {"error": str(exc)}


# ---------------------------------------------------------------------------
# GEPA Optimizer (gepa-mcp-01)
# ---------------------------------------------------------------------------


def get_gepa_optimizer_handler(args: dict) -> dict:
    """Run the GEPA optimization pass via tools.skills.gepa_optimizer.run().

    Scans the capability genome registry for low-fitness entries and applies
    pruning / promotion passes.  With dry_run=True the full scan runs but no
    DB writes are committed.

    Returns:
        dict with keys:
            applied  – list of optimization actions actually applied.
            skipped  – list of candidates skipped (dry_run or low confidence).
            errors   – list of error messages encountered during the pass.
    """
    try:
        from tools.skills.gepa_optimizer import run

        dry_run = bool(args.get("dry_run", False))
        return run(dry_run=dry_run)
    except Exception as exc:
        logger.warning("get_gepa_optimizer_handler: %s", exc)
        return {"applied": [], "skipped": [], "errors": [str(exc)]}
# ── Knowledge Graph temporal handlers ──────────────────────────────────────

def handle_kg_stale_entities(args: dict) -> dict:
    """Find KG nodes older than N days (backs the kg_stale_entities MCP tool —
    previously a dangling stub; logic lives in knowledge_graph.temporal)."""
    try:
        from tools.knowledge_graph.temporal import find_stale_entities
        return find_stale_entities(
            graph_id=args.get("graph_id"),
            stale_days=int(args.get("stale_days", 90)),
        )
    except Exception as exc:
        logger.warning("handle_kg_stale_entities: %s", exc)
        return {"error": str(exc)}


# ── Document Modernization Engine (docmod) handlers ────────────────────────

def handle_docmod_scan(args: dict) -> dict:
    """Scan document(s) for stale content (deterministic verdicts, incremental)."""
    try:
        doc_id = (args.get("doc_id") or "").strip()
        collection_id = (args.get("collection_id") or "").strip() or None
        force = bool(args.get("force", False))
        if doc_id:
            from tools.doc_modernization import scan_document
            return scan_document(doc_id, force=force)
        from tools.doc_modernization import scan_collection
        return scan_collection(collection_id=collection_id, trigger="api", force=force)
    except Exception as exc:
        logger.warning("handle_docmod_scan: %s", exc)
        return {"error": str(exc)}


def handle_docmod_findings(args: dict) -> dict:
    """Latest-state modernization findings (supersede chains resolved)."""
    try:
        from tools.doc_modernization import get_findings
        findings = get_findings(
            doc_id=(args.get("doc_id") or "").strip() or None,
            state=(args.get("state") or "").strip() or None,
            finding_type=(args.get("finding_type") or "").strip() or None,
        )
        return {"count": len(findings), "findings": findings}
    except Exception as exc:
        logger.warning("handle_docmod_findings: %s", exc)
        return {"error": str(exc)}


def handle_docmod_redline(args: dict) -> dict:
    """Draft one TRUST-gated redline for an open finding."""
    try:
        finding_id = (args.get("finding_id") or "").strip()
        if not finding_id:
            return {"error": "finding_id required"}
        from tools.doc_modernization.redline_drafter import draft_redline
        return draft_redline(finding_id).to_dict()
    except Exception as exc:
        logger.warning("handle_docmod_redline: %s", exc)
        return {"error": str(exc)}


# ── Document Intelligence Canvas (DIC) handlers ────────────────────────────

def handle_dic_ingest(args: dict) -> dict:
    """Ingest URL or text into a DIC collection via the DIC search engine."""
    try:
        url = (args.get("url") or "").strip()
        text = (args.get("text") or "").strip()
        title = (args.get("title") or "").strip() or None
        collection_id = (args.get("collection_id") or "default").strip()
        tenant_id = (args.get("tenant_id") or "default").strip()
        if not url and not text:
            return {"error": "url or text required"}
        from tools.document_intelligence.ingest_orchestrator import IngestOrchestrator
        orch = IngestOrchestrator(collection_id=collection_id, tenant_id=tenant_id)
        if url:
            result = orch.ingest_url(url, title=title)
        else:
            result = orch.ingest_text(text, title=title or "MCP Ingested Document")
        return result
    except Exception as exc:
        logger.warning("handle_dic_ingest: %s", exc)
        return {"error": str(exc)}


def handle_dic_search(args: dict) -> dict:
    """BM25+KG search over a DIC collection."""
    try:
        query = (args.get("query") or "").strip()
        collection_id = (args.get("collection_id") or "default").strip()
        tenant_id = (args.get("tenant_id") or "default").strip()
        limit = int(args.get("limit") or 10)
        if not query:
            return {"error": "query required"}
        from tools.document_intelligence.search_engine import DICSearchEngine
        engine = DICSearchEngine(tenant_id=tenant_id)
        results = engine.search(query, collection_id=collection_id, top_k=limit)
        results = [r.to_dict() if hasattr(r, 'to_dict') else (r if isinstance(r, dict) else vars(r)) for r in results]
        return {"results": results, "collection_id": collection_id, "query": query}
    except Exception as exc:
        logger.warning("handle_dic_search: %s", exc)
        return {"error": str(exc)}


def handle_dic_generate(args: dict) -> dict:
    """Generate a structured output (study_guide, faq, timeline, audio) from a DIC collection."""
    try:
        output_type = (args.get("output_type") or "").strip()
        collection_id = (args.get("collection_id") or "default").strip()
        doc_id = (args.get("doc_id") or "").strip() or None
        tenant_id = (args.get("tenant_id") or "default").strip()
        valid_types = ("study_guide", "faq", "timeline", "audio")
        if output_type not in valid_types:
            return {"error": f"output_type must be one of {valid_types}"}
        from tools.document_intelligence import output_generators as _og
        fn_map = {
            "study_guide": _og.generate_study_guide,
            "faq": _og.generate_faq,
            "timeline": _og.generate_timeline,
            "audio": _og.generate_audio_overview,
        }
        result = fn_map[output_type](collection_id, tenant_id, doc_id=doc_id)
        return result
    except Exception as exc:
        logger.warning("handle_dic_generate: %s", exc)
        return {"error": str(exc)}


def handle_dic_chat(args: dict) -> dict:
    """Answer a question grounded in DIC source documents."""
    try:
        question = (args.get("question") or "").strip()
        collection_id = (args.get("collection_id") or "default").strip()
        tenant_id = (args.get("tenant_id") or "default").strip()
        if not question:
            return {"error": "question required"}
        from tools.document_intelligence.search_engine import DICSearchEngine
        engine = DICSearchEngine(tenant_id=tenant_id)
        raw = engine.search(question, collection_id=collection_id, top_k=5)
        results = [r.to_dict() if hasattr(r, 'to_dict') else (r if isinstance(r, dict) else vars(r)) for r in raw]
        answer_parts = [r.get("text", "") or r.get("content", "") for r in results[:3] if r.get("text") or r.get("content")]
        return {
            "answer": " ".join(answer_parts)[:2000] if answer_parts else "No relevant sources found.",
            "citations": [r.get("source", "") for r in results if r.get("source")],
            "collection_id": collection_id,
            "question": question,
        }
    except Exception as exc:
        logger.warning("handle_dic_chat: %s", exc)
        return {"error": str(exc)}


# ────────────────────────────────────────────────────────────────────────────
# NOVA — Autonomous Self-Learning Digital Coworker (5 handlers)
# ────────────────────────────────────────────────────────────────────────────


def handle_nova_get_trust_score(args: dict) -> dict:
    """Return current trust score for an ACE coworker role."""
    try:
        role_id = (args.get("role_id") or "").strip()
        if not role_id:
            return {"error": "role_id required"}
        from tools.ace.trust_calibrator import get_trust_score, get_trust_band
        score = get_trust_score(role_id)
        band = get_trust_band(score)
        return {
            "role_id": role_id,
            "trust_score": score,
            "band": band.name,
            "hitl_mode": band.hitl_mode,
            "max_parallel": band.max_parallel,
            "auto_approve_routine": band.auto_approve_routine,
        }
    except Exception as exc:
        logger.warning("handle_nova_get_trust_score: %s", exc)
        return {"error": str(exc)}


def handle_nova_record_trust_event(args: dict) -> dict:
    """Record a trust calibration event for an ACE coworker role."""
    try:
        role_id = (args.get("role_id") or "").strip()
        event_type = (args.get("event_type") or "").strip()
        source_task_id = (args.get("source_task_id") or "").strip()
        if not role_id or not event_type:
            return {"error": "role_id and event_type required"}
        from tools.ace.trust_calibrator import record_trust_event
        result = record_trust_event(role_id, event_type, source_task_id=source_task_id)
        return result
    except Exception as exc:
        logger.warning("handle_nova_record_trust_event: %s", exc)
        return {"error": str(exc)}


def handle_nova_get_dispatch_config(args: dict) -> dict:
    """Return dispatch configuration for an ACE coworker role."""
    try:
        role_id = (args.get("role_id") or "").strip()
        if not role_id:
            return {"error": "role_id required"}
        from tools.ace.trust_calibrator import get_dispatch_config
        return get_dispatch_config(role_id)
    except Exception as exc:
        logger.warning("handle_nova_get_dispatch_config: %s", exc)
        return {"error": str(exc)}


def handle_nova_evolve_skill(args: dict) -> dict:
    """Run a GEPA-style skill evolution pass for a task_type."""
    try:
        task_type = (args.get("task_type") or "").strip()
        skill_used = (args.get("skill_used") or "").strip()
        dry_run = bool(args.get("dry_run", True))
        if not task_type:
            return {"error": "task_type required"}
        from tools.workflow.reflexion_agent import generate_improvement_artifact
        result = generate_improvement_artifact(task_type, skill_used=skill_used, dry_run=dry_run)
        return result
    except Exception as exc:
        logger.warning("handle_nova_evolve_skill: %s", exc)
        return {"error": str(exc)}


def handle_nova_trust_summary(args: dict) -> dict:
    """Return trust scores and bands for all known ACE coworker roles."""
    try:
        from tools.ace.trust_calibrator import get_trust_summary
        rows = get_trust_summary()
        return {"roles": rows, "total": len(rows)}
    except Exception as exc:
        logger.warning("handle_nova_trust_summary: %s", exc)
        return {"error": str(exc)}


# ── NOVA Skill Generator (adapt-hermes-04) ──────────────────────────────────
# These adapt the (args: dict) MCP calling convention to the keyword-argument
# signatures of tools.nova.skill_generator. The registry cannot point directly
# at those functions because the gateway invokes handlers as handler(args_dict),
# which would pass the whole dict as the first positional (`limit` / `pattern`).


def handle_nova_analyze_patterns(args: dict) -> dict:
    """Scan session history for repeated command patterns suggesting a skill gap.

    Each pattern carries its `confidence` (xrv-shield-02) verbatim from
    `analyze_patterns` — this handler adapts the calling convention and computes
    nothing.
    """
    try:
        limit = int(args.get("limit", 50))
        min_count = int(args.get("min_count", 2))
        scan_injection = bool(args.get("scan_injection", True))
        from tools.nova.skill_generator import analyze_patterns, propose_min_confidence
        patterns = analyze_patterns(
            limit=limit, min_count=min_count, scan_injection=scan_injection
        )
        scored = [p for p in patterns if p.get("confidence") is not None]
        return {
            "patterns": patterns,
            "total": len(patterns),
            # None, never 0, when nothing was scored.
            "scored": len(scored) or None,
            "unmeasurable": len(patterns) - len(scored),
            "propose_min_confidence": propose_min_confidence(),
        }
    except ImportError as exc:
        logger.warning("handle_nova_analyze_patterns import: %s", exc)
        return {"error": "NOVA skill generator not available", "details": str(exc), "status": "pending"}
    except Exception as exc:
        logger.warning("handle_nova_analyze_patterns: %s", exc)
        return {"error": str(exc)}


def handle_nova_generate_skill(args: dict) -> dict:
    """Generate an ICDEV skill spec for a command pattern; queue for SELA harness."""
    try:
        pattern = (args.get("pattern") or "").strip()
        if not pattern:
            return {"error": "pattern required"}
        category = (args.get("category") or "general").strip() or "general"
        dry_run = bool(args.get("dry_run", False))
        from tools.nova.skill_generator import generate_skill_spec
        return generate_skill_spec(pattern, category=category, dry_run=dry_run)
    except ImportError as exc:
        logger.warning("handle_nova_generate_skill import: %s", exc)
        return {"error": "NOVA skill generator not available", "details": str(exc), "status": "pending"}
    except Exception as exc:
        logger.warning("handle_nova_generate_skill: %s", exc)
        return {"error": str(exc)}


def handle_nova_list_skill_queue(args: dict) -> dict:
    """List pending auto-generated skill specs awaiting SELA harness evaluation."""
    try:
        limit = int(args.get("limit", 20))
        from tools.nova.skill_generator import list_queued
        rows = list_queued(limit=limit)
        return {"queued": rows, "total": len(rows)}
    except ImportError as exc:
        logger.warning("handle_nova_list_skill_queue import: %s", exc)
        return {"error": "NOVA skill generator not available", "details": str(exc), "status": "pending"}
    except Exception as exc:
        logger.warning("handle_nova_list_skill_queue: %s", exc)
        return {"error": str(exc)}


def handle_ace_persona_query(args: dict) -> dict:
    """One-shot, persona-informed answer from a single ACE role -- NOT the
    async multi-role ACE team launch. See tools.ace.persona_query for the
    synchronous implementation; the primary caller is cross-repo (e.g.
    idea_lab), which has no other way to consult an ACE persona directly.

    `role_id` is optional if `domain_description` is provided: when no
    known role_id applies, a persona for that domain is generated on the
    fly (or reused, if one was already generated for the same normalized
    domain) via tools.ace.persona_generator, instead of the caller getting
    no consultation at all. The response's `role_id` reports which persona
    actually answered (the caller's input role_id, or the generated one)
    so the caller can record which one was used."""
    try:
        role_id = (args.get("role_id") or "").strip()
        question = (args.get("question") or "").strip()
        context = args.get("context") or ""
        domain_description = (args.get("domain_description") or "").strip()
        if not question:
            return {"error": "question is required"}
        if not role_id and not domain_description:
            return {"error": "role_id or domain_description is required"}

        if not role_id:
            from tools.ace.persona_generator import get_or_generate_persona
            generated = get_or_generate_persona(domain_description)
            role_id = generated["role_id"]

        from tools.ace.persona_query import query_persona
        answer = query_persona(role_id, question, context)
        return {"answer": answer, "role_id": role_id}
    except Exception as exc:
        logger.warning("handle_ace_persona_query: %s", exc)
        return {"error": str(exc)}


def handle_council_query(args: dict) -> dict:
    """Pressure-test a high-stakes question/decision through an LLM Council:
    5 fixed-perspective advisors (Contrarian, First Principles Thinker,
    Expansionist, Outsider, Executor) respond independently, anonymously
    peer-review each other, and a chairman synthesizes a structured verdict.
    See tools.llm.chain_orchestrator.ChainOrchestrator.invoke_council. Primary
    caller is cross-repo (e.g. idea_lab), pressure-testing a validated idea
    before committing to it.

    Routed through the governed ``cortex.reason`` facade (mode="council") rather
    than calling ``router.invoke_council`` directly, so the call carries the full
    TRUST chain — input injection screen + input redaction, output redaction,
    provenance record, and an append-only cortex_audit row — instead of being an
    ungoverned LLM egress. ``reason`` resolves "council" to the same
    ``invoke_council`` orchestration and the same ``idealab_council_query``
    routing function, and the response shape here is unchanged for the live
    cross-repo callers: the chairman verdict is ``result.text``, and the chain
    telemetry is on ``result.data``."""
    try:
        question = (args.get("question") or "").strip()
        context = args.get("context") or ""
        if not question:
            return {"error": "question is required"}

        from tools.cortex import api as cortex_api

        user_content = f"Context:\n{context}\n\nQuestion:\n{question}" if context else question
        result = cortex_api.reason(
            user_content,
            mode="council",
            function="idealab_council_query",
        )
        return {
            "verdict": (result.text or "").strip(),
            "advisor_rounds": [
                r for r in (result.data.get("chain_rounds") or [])
                if str(r.get("step", "")).startswith("advisor:")
            ],
            "stop_reason": result.data.get("stop_reason"),
        }
    except Exception as exc:
        logger.warning("handle_council_query: %s", exc)
        return {"error": str(exc)}


# ── PVM — Predictive Vulnerability Management ─────────────────────────────────

def handle_pvm_predict_risk(args: dict) -> dict:
    """Score one CVE advisory and write to nc_vuln_predictions."""
    try:
        advisory_id = int(args["advisory_id"])
        from tools.network.vuln_predictor import predict_advisory_risk
        return predict_advisory_risk(advisory_id)
    except Exception as exc:
        logger.warning("handle_pvm_predict_risk: %s", exc)
        return {"error": str(exc)}


def handle_pvm_predict_all(args: dict) -> dict:
    """Score all open advisories and return predictions."""
    try:
        from tools.network.vuln_predictor import predict_all_open_advisories
        results = predict_all_open_advisories()
        return {"predictions": results, "total": len(results)}
    except Exception as exc:
        logger.warning("handle_pvm_predict_all: %s", exc)
        return {"error": str(exc)}


def handle_pvm_top_risks(args: dict) -> dict:
    """Return top-N advisories by latest composite risk score."""
    try:
        limit = int(args.get("limit", 20))
        from tools.network.vuln_predictor import get_top_risks
        rows = get_top_risks(limit=limit)
        return {"risks": rows, "total": len(rows)}
    except Exception as exc:
        logger.warning("handle_pvm_top_risks: %s", exc)
        return {"error": str(exc)}


def handle_pvm_map_attack_surface(args: dict) -> dict:
    """Run NQE+CVE attack surface correlation pass."""
    try:
        network_id = args.get("network_id")
        from tools.network.attack_surface_mapper import map_attack_surface
        return map_attack_surface(network_id=network_id)
    except Exception as exc:
        logger.warning("handle_pvm_map_attack_surface: %s", exc)
        return {"error": str(exc)}


def handle_pvm_score_triage(args: dict) -> dict:
    """4-factor Bayesian triage scoring with HITL gate."""
    try:
        advisory_ids = args.get("advisory_ids") or []
        advisory_ids = [int(x) for x in advisory_ids]
        from tools.network.vuln_triage_engine import score_advisories
        return score_advisories(advisory_ids=advisory_ids if advisory_ids else None)
    except Exception as exc:
        logger.warning("handle_pvm_score_triage: %s", exc)
        return {"error": str(exc)}


def handle_pvm_create_patch_plan(args: dict) -> dict:
    """Create an AI patch plan for approved advisories."""
    try:
        approved_by = args.get("approved_by", "mcp")
        from tools.network.patch_planner import create_patch_plan
        return create_patch_plan(approved_by=approved_by)
    except Exception as exc:
        logger.warning("handle_pvm_create_patch_plan: %s", exc)
        return {"error": str(exc)}


def handle_rfi_demand_scan(args: dict) -> dict:
    """RFI capability-gap demand: list cross-RFI demand signals, or re-scan open
    gaps and emit atomic SUGGESTED kanban build tasks. See tools/govcon/rfi_demand.py."""
    try:
        from tools.govcon import rfi_demand

        mode = (args.get("mode") or "list").lower()
        if mode == "scan":
            return rfi_demand.scan(min_priority=args.get("min_priority"))
        return {"signals": rfi_demand.list_demand_signals(limit=int(args.get("limit") or 50))}
    except Exception as exc:
        logger.warning("handle_rfi_demand_scan: %s", exc)
        return {"error": str(exc)}


# ===========================================================================
# Category: infra — Pipeline Design Canvas (PDC)
# ===========================================================================


def _pdc_resolve_graph(args: dict) -> tuple:
    """Resolve a pipeline graph + name from args.

    Prefers an inline ``graph`` dict; otherwise loads the pipeline row identified
    by ``pipeline_id`` from the pipeline-canvas DB. Returns (graph, name, error).
    """
    graph = args.get("graph")
    name = args.get("name") or "pipeline"
    if isinstance(graph, dict) and graph:
        return graph, name, None
    pipeline_id = args.get("pipeline_id")
    if not pipeline_id:
        return None, name, "provide either graph or pipeline_id"
    try:
        from tools.pipeline.db.init_db import get_connection

        conn = get_connection()
        try:
            row = conn.execute(
                "SELECT name, graph_json FROM pipelines WHERE id=%s", (pipeline_id,)
            ).fetchone()
        finally:
            conn.close()
    except Exception as exc:
        return None, name, f"pipeline lookup failed: {exc}"
    if not row:
        return None, name, f"pipeline not found: {pipeline_id}"
    row = dict(row)
    try:
        graph = json.loads(row.get("graph_json") or "{}")
    except (json.JSONDecodeError, TypeError):
        return None, name, "corrupt graph_json"
    return graph, (args.get("name") or row.get("name") or "pipeline"), None


def handle_pdc_analyze(args: dict) -> dict:
    """Detect PDC pipeline architectural anti-patterns."""
    try:
        graph, _name, err = _pdc_resolve_graph(args)
        if err:
            return {"error": err}
        from tools.pipeline.antipattern_detector import detect_antipatterns
        from tools.pipeline.constants import analysis_graph

        graph = analysis_graph(graph)
        findings = detect_antipatterns(graph.get("nodes", []), graph.get("edges", []))
        return {"findings": findings, "count": len(findings)}
    except Exception as exc:
        logger.warning("handle_pdc_analyze: %s", exc)
        return {"error": str(exc)}


def handle_pdc_validate(args: dict) -> dict:
    """Generate + validate the IaC deploy bundle for a PDC pipeline."""
    try:
        graph, name, err = _pdc_resolve_graph(args)
        if err:
            return {"error": err}
        from tools.pipeline.iac_validator import validate_deploy_bundle_from_generator

        return validate_deploy_bundle_from_generator(
            graph,
            name,
            target_csp=args.get("target_csp", "auto"),
            max_layer=int(args.get("max_layer") or 3),
        )
    except Exception as exc:
        logger.warning("handle_pdc_validate: %s", exc)
        return {"error": str(exc)}


def handle_pdc_export(args: dict) -> dict:
    """Export a PDC pipeline graph to a target CI/CD format."""
    try:
        graph, name, err = _pdc_resolve_graph(args)
        if err:
            return {"error": err}
        from tools.pipeline.export import export_pipeline

        return export_pipeline(graph, name, args.get("format", "gitlab_ci"))
    except Exception as exc:
        logger.warning("handle_pdc_export: %s", exc)
        return {"error": str(exc)}


# ---------------------------------------------------------------------------
# LLM proxy virtual keys (lpx-keys-01)
# ---------------------------------------------------------------------------

def handle_proxy_key_issue(args: dict) -> dict:
    """Issue an LLM-proxy virtual key. Key returned once; only a hash is stored."""
    try:
        from tools.llm.proxy_keys import issue_key

        return issue_key(
            alias=args.get("alias"),
            scope_type=args.get("scope_type", "tenant"),
            scope_ref=args.get("scope_ref"),
            session_id=args.get("session_id"),
            max_budget_usd=args.get("max_budget_usd"),
            budget_window=args.get("budget_window", "none"),
            rpm_limit=args.get("rpm_limit"),
            tpm_limit=args.get("tpm_limit"),
            expires_at=args.get("expires_at"),
            tenant_id=args.get("tenant_id"),
            classification=args.get("classification"),
            created_by=args.get("created_by"),
        )
    except Exception as exc:
        logger.warning("handle_proxy_key_issue: %s", exc)
        return {"error": str(exc)}


def handle_proxy_key_list(args: dict) -> dict:
    """List issued LLM-proxy virtual keys (metadata only)."""
    try:
        from tools.llm.proxy_keys import list_keys

        return {
            "keys": list_keys(
                scope_type=args.get("scope_type"),
                scope_ref=args.get("scope_ref"),
                session_id=args.get("session_id"),
                status=args.get("status"),
            )
        }
    except Exception as exc:
        logger.warning("handle_proxy_key_list: %s", exc)
        return {"error": str(exc)}


def handle_proxy_key_show(args: dict) -> dict:
    """Show one LLM-proxy virtual key by id (metadata only)."""
    try:
        from tools.llm.proxy_keys import show_key

        row = show_key(args.get("key_id"))
        return row if row else {"error": "not found", "key_id": args.get("key_id")}
    except Exception as exc:
        logger.warning("handle_proxy_key_show: %s", exc)
        return {"error": str(exc)}


# ============================================================
# REGISTRY GAP CLOSURE (oss-fix-01)
#
# The 57 handlers below were referenced by tool_registry.py but never
# implemented, so unified_server._resolve_handler() silently substituted a
# stub returning {"error": "Module not available", "status": "pending"}.
# Every handler here is verified against its backing tool's argparse surface.
# tests/mcp/test_registry_handler_coverage.py enforces that no registry entry
# may regress to the stub path again.
# ============================================================


# ---------------------------------------------------------------------------
# Security — sandboxed execution (D-SEC-10)
# ---------------------------------------------------------------------------


def handle_sandbox_execute(args: dict) -> dict:
    """Execute code in a container sandbox with resource limits (D-SEC-10).

    Pattern A (direct import): code payloads are multi-line and may exceed
    command-line length limits, so the SandboxExecutor API is called directly
    rather than shelling out to the CLI.

    Network access defaults to the config value (False) unless explicitly
    requested. Timeout is clamped by the executor against max_timeout_seconds.
    """
    code = args.get("code")
    language = args.get("language")
    if not code:
        return {"error": "sandbox_execute requires 'code'", "status": "failed"}
    if not language:
        return {"error": "sandbox_execute requires 'language'", "status": "failed"}

    try:
        from tools.security.sandbox_executor import SandboxExecutor

        executor = SandboxExecutor()
        result = executor.execute(
            code=str(code),
            language=str(language),
            timeout_seconds=args.get("timeout_seconds"),
            max_memory_mb=args.get("max_memory_mb"),
            network_enabled=args.get("network_enabled"),
            libraries=args.get("libraries") or None,
            executor_type="mcp",
            actor=args.get("actor"),
            project_id=args.get("project_id"),
            tenant_id=args.get("tenant_id"),
        )
        return result.to_dict()
    except Exception as exc:
        logger.warning("handle_sandbox_execute: %s", exc)
        return {"error": str(exc), "status": "failed"}


# ---------------------------------------------------------------------------
# Compliance — FedRAMP 20x, OWASP ASI, SLSA, SWFT, VEX
# ---------------------------------------------------------------------------


def handle_sbom_validate_minimum_elements(args: dict) -> dict:
    """Score an SBOM against the 2026 Minimum Elements (sbx-sig-02).

    Pattern A (direct import) rather than a subprocess: the validator is a
    pure function over a file and its report is already a dict, so shelling
    out would only add a JSON round-trip and swallow the distinction between
    "unreadable document" (exit 2) and "low score" (exit 1) that the CLI is
    careful to keep. Works on third-party SBOMs, which is why no project_id
    is required.
    """
    sbom_path = args.get("sbom_path")
    if not sbom_path:
        raise ValueError("'sbom_path' is required")

    try:
        from tools.compliance.sbom_minimum_elements_validator import (
            UnsupportedFormatError,
            record_assessment,
            validate_file,
        )
    except ImportError as exc:
        return {"error": f"sbom_minimum_elements_validator not available: {exc}"}

    try:
        report = validate_file(sbom_path)
    except (FileNotFoundError, UnsupportedFormatError) as exc:
        return {"error": str(exc), "sbom_path": str(sbom_path), "conformant": False}

    if args.get("record"):
        try:
            record_assessment(report, project_id=args.get("project_id"), db_path=str(DB_PATH))
            report["recorded"] = True
        except Exception as exc:  # noqa: BLE001 — recording must not mask the score
            report["recorded"] = False
            report["record_error"] = str(exc)

    return report


def handle_fedramp_ksi_generate(args: dict) -> dict:
    """Generate FedRAMP 20x KSI evidence for continuous authorization."""
    cli_args = ["--project-id", str(args.get("project_id", ""))]
    if args.get("ksi_id"):
        cli_args.extend(["--ksi-id", str(args["ksi_id"])])
    else:
        cli_args.append("--all")
    return _run_cli("tools/compliance/fedramp_ksi_generator.py", cli_args)


def handle_fedramp_authorization_package(args: dict) -> dict:
    """Bundle a FedRAMP 20x authorization package (OSCAL SSP + KSI evidence)."""
    cli_args = ["--project-id", str(args.get("project_id", ""))]
    if args.get("output_dir"):
        cli_args.extend(["--output-dir", str(args["output_dir"])])
    return _run_cli("tools/compliance/fedramp_authorization_packager.py", cli_args, timeout=600)


def handle_owasp_asi_assess(args: dict) -> dict:
    """Run the OWASP ASI01-ASI10 Agentic AI risk assessment."""
    cli_args = ["--project-id", str(args.get("project_id", ""))]
    if args.get("project_dir"):
        cli_args.extend(["--project-dir", str(args["project_dir"])])
    return _run_cli("tools/compliance/owasp_asi_assessor.py", cli_args)


def handle_slsa_generate(args: dict) -> dict:
    """Generate a SLSA v1.0 provenance statement from build evidence (D341)."""
    cli_args = ["--project-id", str(args.get("project_id", "")), "--generate"]
    if args.get("target_level") is not None:
        cli_args.extend(["--target-level", str(args["target_level"])])
    return _run_cli("tools/compliance/slsa_attestation_generator.py", cli_args)


def handle_slsa_verify(args: dict) -> dict:
    """Verify a project meets its target SLSA level, with gap analysis."""
    cli_args = ["--project-id", str(args.get("project_id", "")), "--verify"]
    if args.get("target_level") is not None:
        cli_args.extend(["--target-level", str(args["target_level"])])
    # Evidence about the artifact (xrv-bin-03). Omitting all three leaves the
    # result byte-identical to what this handler has always returned.
    for flag in ("artifact", "attestation", "sbom"):
        if args.get(flag):
            cli_args.extend(["--" + flag, str(args[flag])])
    return _run_cli("tools/compliance/slsa_attestation_generator.py", cli_args)


def handle_vex_generate(args: dict) -> dict:
    """Generate a VEX (Vulnerability Exploitability eXchange) document."""
    cli_args = ["--project-id", str(args.get("project_id", "")), "--vex"]
    return _run_cli("tools/compliance/slsa_attestation_generator.py", cli_args)


def handle_swft_bundle(args: dict) -> dict:
    """Bundle a DoD SWFT evidence package (SLSA + SBOM + VEX + artifacts)."""
    cli_args = ["--project-id", str(args.get("project_id", "")), "--bundle"]
    if args.get("output_dir"):
        cli_args.extend(["--output-dir", str(args["output_dir"])])
    return _run_cli("tools/compliance/swft_evidence_bundler.py", cli_args, timeout=600)


# ---------------------------------------------------------------------------
# RAG — CRAG benchmark, query classification, quality feedback
# ---------------------------------------------------------------------------


def handle_crag_benchmark_run(args: dict) -> dict:
    """Run a CRAG benchmark evaluation campaign (D-RAG-23)."""
    cli_args = ["--benchmark-crag"]
    if args.get("test_set_path"):
        cli_args.extend(["--test-set", str(args["test_set_path"])])
    if args.get("task_type"):
        cli_args.extend(["--task-type", str(args["task_type"])])
    if args.get("campaign_name"):
        cli_args.extend(["--campaign-name", str(args["campaign_name"])])
    return _run_cli("tools/rag/crag_evaluator.py", cli_args, timeout=1800)


def handle_query_classify(args: dict) -> dict:
    """Classify a RAG query into the 4-label taxonomy (D-RAG-24)."""
    cli_args = ["--classify", "--query", str(args.get("query", ""))]
    if args.get("context"):
        cli_args.extend(["--context", str(args["context"])])
    return _run_cli("tools/rag/query_classifier.py", cli_args)


def handle_quality_feedback_run(args: dict) -> dict:
    """Run the RAG quality feedback loop; dry_run checks without writing."""
    cli_args = ["--dry-run"] if args.get("dry_run") else ["--run"]
    return _run_cli("tools/rag/quality_feedback_loop.py", cli_args, timeout=900)


# ---------------------------------------------------------------------------
# Knowledge Graph — GraphRAG, enrichment, crosswalk, resolution, federation
# ---------------------------------------------------------------------------


def handle_kg_search(args: dict) -> dict:
    """Search the Knowledge Graph via GraphRAG with a scoring profile."""
    cli_args = ["--query", str(args.get("query", ""))]
    if args.get("project_id"):
        cli_args.extend(["--project-id", str(args["project_id"])])
    if args.get("profile"):
        cli_args.extend(["--profile", str(args["profile"])])
    if args.get("top_k") is not None:
        cli_args.extend(["--top-k", str(args["top_k"])])
    return _run_cli("tools/knowledge_graph/graph_rag.py", cli_args, timeout=600)


def handle_kg_enrich(args: dict) -> dict:
    """Compute centrality scores and/or entity embeddings for a graph (D-KARL-7)."""
    cli_args = ["--graph-id", str(args.get("graph_id", ""))]
    centrality = bool(args.get("centrality"))
    embeddings = bool(args.get("embeddings"))
    if centrality and embeddings:
        cli_args.append("--all")
    elif centrality:
        cli_args.append("--centrality")
    elif embeddings:
        cli_args.append("--embeddings")
    else:
        cli_args.append("--all")
    return _run_cli("tools/knowledge_graph/enricher.py", cli_args, timeout=900)


def handle_kg_generate_ft_pairs(args: dict) -> dict:
    """Generate fine-tuning training pairs from graph structures (D-KARL-6)."""
    cli_args = ["--graph-id", str(args.get("graph_id", ""))]
    if args.get("dataset_id"):
        cli_args.extend(["--dataset-id", str(args["dataset_id"])])
    if args.get("strategy"):
        cli_args.extend(["--strategy", str(args["strategy"])])
    return _run_cli("tools/finetune/kg_pair_generator.py", cli_args, timeout=900)


def handle_kg_compliance_build(args: dict) -> dict:
    """Build the compliance crosswalk knowledge graph."""
    cli_args = ["--build"]
    if args.get("project_id"):
        cli_args.extend(["--project-id", str(args["project_id"])])
    return _run_cli("tools/knowledge_graph/compliance_graph.py", cli_args, timeout=600)


def handle_kg_compliance_crosswalk(args: dict) -> dict:
    """Look up crosswalk mappings for a control to a target framework."""
    cli_args = [
        "--crosswalk",
        str(args.get("control_id", "")),
        "--target",
        str(args.get("target", "")),
    ]
    if args.get("project_id"):
        cli_args.extend(["--project-id", str(args["project_id"])])
    return _run_cli("tools/knowledge_graph/compliance_graph.py", cli_args)


def handle_kg_compliance_coverage(args: dict) -> dict:
    """Compute coverage statistics for a framework in the crosswalk graph."""
    cli_args = ["--coverage", str(args.get("framework", ""))]
    if args.get("project_id"):
        cli_args.extend(["--project-id", str(args["project_id"])])
    return _run_cli("tools/knowledge_graph/compliance_graph.py", cli_args)


def handle_kg_find_duplicates(args: dict) -> dict:
    """Find duplicate entities by label similarity and embedding distance."""
    cli_args = ["--find-duplicates"]
    if args.get("graph_id"):
        cli_args.extend(["--graph-id", str(args["graph_id"])])
    if args.get("threshold") is not None:
        cli_args.extend(["--threshold", str(args["threshold"])])
    return _run_cli("tools/knowledge_graph/disambiguator.py", cli_args, timeout=600)


def handle_kg_merge_entities(args: dict) -> dict:
    """Merge two duplicate entities, combining edges and metadata."""
    cli_args = [
        "--merge",
        "--source",
        str(args.get("source_id", "")),
        "--target",
        str(args.get("target_id", "")),
    ]
    return _run_cli("tools/knowledge_graph/disambiguator.py", cli_args)


def handle_kg_add_alias(args: dict) -> dict:
    """Add an alias label to a graph node for improved search recall."""
    cli_args = [
        "--add-alias",
        "--node-id",
        str(args.get("node_id", "")),
        "--alias",
        str(args.get("alias", "")),
    ]
    return _run_cli("tools/knowledge_graph/disambiguator.py", cli_args)


def handle_kg_resolve_ambiguous(args: dict) -> dict:
    """Resolve an ambiguous label to a specific node using context."""
    cli_args = ["--resolve", str(args.get("label", ""))]
    if args.get("context"):
        cli_args.extend(["--context", str(args["context"])])
    if args.get("graph_id"):
        cli_args.extend(["--graph-id", str(args["graph_id"])])
    return _run_cli("tools/knowledge_graph/disambiguator.py", cli_args)


def _projects_csv(value) -> str:
    """Normalize a projects list/string into the comma-separated CLI form."""
    if isinstance(value, (list, tuple)):
        return ",".join(str(p) for p in value)
    return str(value)


def handle_kg_federated_search(args: dict) -> dict:
    """Search across knowledge graphs from multiple projects."""
    cli_args = ["--search", str(args.get("query", ""))]
    if args.get("projects"):
        cli_args.extend(["--projects", _projects_csv(args["projects"])])
    if args.get("profile"):
        cli_args.extend(["--profile", str(args["profile"])])
    if args.get("top_k") is not None:
        cli_args.extend(["--top-k", str(args["top_k"])])
    return _run_cli("tools/knowledge_graph/federation.py", cli_args, timeout=600)


def handle_kg_shared_entities(args: dict) -> dict:
    """Find entities shared between two project knowledge graphs."""
    # --shared takes exactly two positional values (PROJ_A PROJ_B).
    cli_args = ["--shared", str(args.get("project_a", "")), str(args.get("project_b", ""))]
    return _run_cli("tools/knowledge_graph/federation.py", cli_args, timeout=600)


def handle_kg_create_view(args: dict) -> dict:
    """Create a federated view combining graphs from multiple projects."""
    cli_args = ["--create-view", str(args.get("name", ""))]
    # The CLI errors without --projects, so always forward it.
    cli_args.extend(["--projects", _projects_csv(args.get("projects", ""))])
    return _run_cli("tools/knowledge_graph/federation.py", cli_args)


def handle_kg_cross_project_coverage(args: dict) -> dict:
    """Compute cross-project compliance coverage across federated graphs."""
    cli_args = ["--coverage", str(args.get("framework", ""))]
    if args.get("projects"):
        cli_args.extend(["--projects", _projects_csv(args["projects"])])
    return _run_cli("tools/knowledge_graph/federation.py", cli_args, timeout=600)


def handle_kg_time_range(args: dict) -> dict:
    """Query graph nodes and edges created or modified within a time range."""
    cli_args = ["--range", "--start", str(args.get("start", "")), "--end", str(args.get("end", ""))]
    if args.get("graph_id"):
        cli_args.extend(["--graph-id", str(args["graph_id"])])
    if args.get("entity_type"):
        cli_args.extend(["--entity-type", str(args["entity_type"])])
    return _run_cli("tools/knowledge_graph/temporal.py", cli_args)


def handle_kg_graph_evolution(args: dict) -> dict:
    """Show how a knowledge graph evolved over time (counts per interval)."""
    cli_args = ["--evolution", "--graph-id", str(args.get("graph_id", ""))]
    if args.get("interval"):
        cli_args.extend(["--interval", str(args["interval"])])
    if args.get("limit") is not None:
        cli_args.extend(["--limit", str(args["limit"])])
    return _run_cli("tools/knowledge_graph/temporal.py", cli_args)


def handle_kg_recent_changes(args: dict) -> dict:
    """List recently created or modified nodes and edges."""
    cli_args = ["--recent"]
    if args.get("days") is not None:
        cli_args.extend(["--days", str(args["days"])])
    if args.get("graph_id"):
        cli_args.extend(["--graph-id", str(args["graph_id"])])
    return _run_cli("tools/knowledge_graph/temporal.py", cli_args)


def handle_kg_temporal_diff(args: dict) -> dict:
    """Compute the diff between two snapshots of a graph at different dates."""
    cli_args = [
        "--diff",
        "--graph-id",
        str(args.get("graph_id", "")),
        "--date-a",
        str(args.get("date_a", "")),
        "--date-b",
        str(args.get("date_b", "")),
    ]
    return _run_cli("tools/knowledge_graph/temporal.py", cli_args)


# ---------------------------------------------------------------------------
# Fine-tuning — RAG-to-FT pipeline, quality gate, hyperparameter search
# ---------------------------------------------------------------------------


def handle_ft_pipeline_run(args: dict) -> dict:
    """Run the automated RAG-to-FT pipeline (detect, generate, trigger)."""
    cli_args = ["--dry-run"] if args.get("dry_run") else ["--run"]
    if args.get("source_type"):
        cli_args.extend(["--source-type", str(args["source_type"])])
    if args.get("run_type"):
        cli_args.extend(["--run-type", str(args["run_type"])])
    return _run_cli("tools/finetune/rag_ft_pipeline.py", cli_args, timeout=1800)


def handle_ft_quality_check(args: dict) -> dict:
    """Check RAG quality metrics against thresholds (D-KARL-9)."""
    return _run_cli("tools/finetune/quality_monitor.py", ["--check"], timeout=600)


def handle_ft_hp_create(args: dict) -> dict:
    """Create a hyperparameter search over LoRA params for a dataset."""
    cli_args = ["--create", "--dataset-id", str(args.get("dataset_id", ""))]
    if args.get("method"):
        cli_args.extend(["--method", str(args["method"])])
    if args.get("max_trials") is not None:
        cli_args.extend(["--max-trials", str(args["max_trials"])])
    return _run_cli("tools/finetune/hp_search.py", cli_args)


def handle_ft_hp_run_next(args: dict) -> dict:
    """Launch the next pending trial in a hyperparameter search."""
    cli_args = ["--run-next", "--search-id", str(args.get("search_id", ""))]
    return _run_cli("tools/finetune/hp_search.py", cli_args, timeout=900)


def handle_ft_hp_record(args: dict) -> dict:
    """Record evaluation results for a completed HP search trial."""
    cli_args = [
        "--record",
        "--trial-id",
        str(args.get("trial_id", "")),
        "--score",
        str(args.get("score", "")),
    ]
    return _run_cli("tools/finetune/hp_search.py", cli_args)


def handle_ft_hp_status(args: dict) -> dict:
    """Get status and progress of a hyperparameter search."""
    cli_args = ["--status", "--search-id", str(args.get("search_id", ""))]
    return _run_cli("tools/finetune/hp_search.py", cli_args)


def handle_ft_hp_list(args: dict) -> dict:
    """List all hyperparameter searches with summary stats."""
    cli_args = ["--list"]
    if args.get("filter_status"):
        cli_args.extend(["--filter-status", str(args["filter_status"])])
    return _run_cli("tools/finetune/hp_search.py", cli_args)


# ---------------------------------------------------------------------------
# LLMOps — gateway, prompt registry, cost intelligence, model monitoring
# ---------------------------------------------------------------------------


def handle_llm_gateway_stats(args: dict) -> dict:
    """Get LLM Gateway statistics (injection blocks, PII scrubs, rate limits)."""
    return _run_cli("tools/llm/gateway.py", ["--stats"])


def handle_llm_gateway_check(args: dict) -> dict:
    """Run pre-invoke checks on a prompt: injection, PII, length validation."""
    cli_args = ["--check-text", str(args.get("text", ""))]
    return _run_cli("tools/llm/gateway.py", cli_args)


def handle_prompt_registry_list(args: dict) -> dict:
    """List registered prompt templates with version and A/B state."""
    result = _run_cli("tools/llm/prompt_registry.py", ["--list"])
    # The CLI has no server-side function filter, so apply it here.
    func = args.get("function_filter")
    if func and isinstance(result, dict) and isinstance(result.get("prompts"), list):
        result = dict(result)
        result["prompts"] = [p for p in result["prompts"] if p.get("function_name") == func]
        result["filtered_by_function"] = func
    return result


def handle_prompt_registry_register(args: dict) -> dict:
    """Register a new prompt template version with content hash and audit."""
    cli_args = [
        "--register",
        "--name",
        str(args.get("name", "")),
        "--template-text",
        str(args.get("template", "")),
        "--function",
        str(args.get("function", "")),
    ]
    return _run_cli("tools/llm/prompt_registry.py", cli_args)


def handle_prompt_registry_activate(args: dict) -> dict:
    """Activate a specific version of a prompt template for production."""
    cli_args = [
        "--activate",
        "--name",
        str(args.get("name", "")),
        "--version",
        str(args.get("version", "")),
    ]
    return _run_cli("tools/llm/prompt_registry.py", cli_args)


def handle_cost_intelligence_dashboard(args: dict) -> dict:
    """LLM spend dashboard: per-agent and per-model costs, budget, anomalies."""
    cli_args = ["--dashboard"]
    if args.get("agent"):
        cli_args.extend(["--agent", str(args["agent"])])
    return _run_cli("tools/llm/cost_intelligence.py", cli_args)


def handle_cost_intelligence_anomalies(args: dict) -> dict:
    """Detect spend anomalies via z-score analysis on token usage."""
    cli_args = ["--anomalies"]
    if args.get("lookback") is not None:
        cli_args.extend(["--lookback", str(args["lookback"])])
    return _run_cli("tools/llm/cost_intelligence.py", cli_args)


def handle_cost_intelligence_recommend(args: dict) -> dict:
    """Generate cost optimization recommendations."""
    cli_args = ["--recommend"]
    if args.get("function"):
        cli_args.extend(["--function", str(args["function"])])
    return _run_cli("tools/llm/cost_intelligence.py", cli_args)


def handle_model_monitor_health(args: dict) -> dict:
    """Model health dashboard: quality, latency percentiles, token trends."""
    cli_args = ["--health"]
    if args.get("model"):
        cli_args.extend(["--model", str(args["model"])])
    if args.get("function"):
        cli_args.extend(["--function", str(args["function"])])
    if args.get("days") is not None:
        cli_args.extend(["--window-days", str(args["days"])])
    return _run_cli("tools/llm/model_monitor.py", cli_args)


def handle_model_monitor_drift(args: dict) -> dict:
    """Run statistical drift detection (Welch t-test) on model metrics."""
    cli_args = ["--detect-drift", "--model", str(args.get("model", ""))]
    if args.get("function"):
        cli_args.extend(["--function", str(args["function"])])
    if args.get("window_days") is not None:
        cli_args.extend(["--window-days", str(args["window_days"])])
    return _run_cli("tools/llm/model_monitor.py", cli_args, timeout=600)


# ---------------------------------------------------------------------------
# Agent topology — dependency graph, SPOF, air-gap analysis
# ---------------------------------------------------------------------------


def handle_topology_build(args: dict) -> dict:
    """Build the agent dependency graph (agents to functions to providers)."""
    return _run_cli("tools/agent/topology.py", ["--build"], timeout=600)


def handle_topology_spof(args: dict) -> dict:
    """Detect single points of failure in the agent topology graph."""
    return _run_cli("tools/agent/topology.py", ["--spof"], timeout=600)


def handle_topology_airgap(args: dict) -> dict:
    """Analyze which functions can operate without cloud providers."""
    return _run_cli("tools/agent/topology.py", ["--air-gap-check"], timeout=600)


# ---------------------------------------------------------------------------
# SRE — SLOs, runbooks, incident command
# ---------------------------------------------------------------------------


def handle_slo_define(args: dict) -> dict:
    """Define a service-level objective with target and measurement window."""
    service = str(args.get("service", ""))
    slo_type = str(args.get("slo_type", ""))
    # The CLI requires --name; derive a stable one when the caller omits it.
    name = str(args.get("name") or f"{service}-{slo_type}")
    cli_args = [
        "--create",
        "--service",
        service,
        "--name",
        name,
        "--type",
        slo_type,
        "--target",
        str(args.get("target", "")),
    ]
    if args.get("window_days") is not None:
        cli_args.extend(["--window", str(args["window_days"])])
    return _run_cli("tools/sre/slo_manager.py", cli_args)


def handle_slo_measure(args: dict) -> dict:
    """Record an SLO measurement and calculate burn rate against budget."""
    cli_args = [
        "--record",
        "--slo-id",
        str(args.get("slo_id", "")),
        "--value",
        str(args.get("value", "")),
    ]
    if args.get("good") is not None:
        cli_args.extend(["--good", str(args["good"])])
    if args.get("total") is not None:
        cli_args.extend(["--total", str(args["total"])])
    if args.get("source"):
        cli_args.extend(["--source", str(args["source"])])
    return _run_cli("tools/sre/slo_manager.py", cli_args)


def handle_slo_dashboard(args: dict) -> dict:
    """SLO dashboard: objectives with status, burn rate, remaining budget."""
    result = _run_cli("tools/sre/slo_manager.py", ["--dashboard"])
    # get_slo_dashboard() takes no service filter, so narrow the result here.
    service = args.get("service")
    if service and isinstance(result, dict) and isinstance(result.get("slos"), list):
        result = dict(result)
        result["slos"] = [s for s in result["slos"] if s.get("service") == service]
        result["filtered_by_service"] = service
    return result


def handle_runbook_register(args: dict) -> dict:
    """Register an automated runbook with alert matching and risk tier.

    Pattern A (direct import): runbook_executor.py exposes no --register flag,
    but create_runbook() is a clean Python API.
    """
    try:
        from tools.sre.runbook_executor import create_runbook

        command = args.get("command", "")
        steps = command if isinstance(command, list) else [{"command": str(command)}]
        return create_runbook(
            name=str(args.get("name", "")),
            description=str(args.get("description", "")),
            trigger_pattern=str(args.get("alert_pattern", "")),
            steps=steps,
            risk_level=str(args.get("risk_tier") or "green"),
        )
    except Exception as exc:
        logger.warning("handle_runbook_register: %s", exc)
        return {"error": str(exc)}


def handle_runbook_execute(args: dict) -> dict:
    """Execute a runbook against an alert, respecting its risk tier."""
    cli_args = ["--execute", "--runbook-id", str(args.get("runbook_id", ""))]
    if args.get("alert_message"):
        cli_args.extend(["--trigger", str(args["alert_message"])])
    if args.get("dry_run"):
        cli_args.append("--dry-run")
    return _run_cli("tools/sre/runbook_executor.py", cli_args, timeout=900)


def handle_incident_create(args: dict) -> dict:
    """Create an incident with severity, auto-triage, and escalation."""
    cli_args = [
        "--create",
        "--title",
        str(args.get("title", "")),
        "--severity",
        str(args.get("severity", "")),
        # The CLI requires --service; default rather than fail the call.
        "--service",
        str(args.get("service") or "unspecified"),
    ]
    if args.get("description"):
        cli_args.extend(["--alert-source", str(args["description"])])
    return _run_cli("tools/sre/incident_commander.py", cli_args)


# Maps the incident_update `status` argument onto incident_commander verbs.
_INCIDENT_STATUS_VERBS = {
    "triaged": "--triage",
    "triage": "--triage",
    "escalated": "--escalate",
    "escalate": "--escalate",
    "resolved": "--resolve",
    "resolve": "--resolve",
    "closed": "--close",
    "close": "--close",
}


def handle_incident_update(args: dict) -> dict:
    """Update incident status (triage, escalate, resolve, or close)."""
    status = str(args.get("status", "")).strip().lower()
    verb = _INCIDENT_STATUS_VERBS.get(status)
    if not verb:
        return {
            "error": f"Unsupported status {status!r}",
            "supported": sorted(set(_INCIDENT_STATUS_VERBS)),
        }

    cli_args = [verb, "--id", str(args.get("incident_id", ""))]
    note = args.get("note")
    if verb == "--triage" and note:
        cli_args.extend(["--root-cause", str(note)])
    elif verb == "--escalate":
        # --escalate requires a reason; fall back to a placeholder.
        cli_args.extend(["--reason", str(note or "escalated via MCP")])
    return _run_cli("tools/sre/incident_commander.py", cli_args)


def handle_incident_dashboard(args: dict) -> dict:
    """Incident dashboard: open incidents plus MTTR statistics."""
    list_args = ["--list"]
    if args.get("status_filter"):
        list_args.extend(["--status", str(args["status_filter"])])
    incidents = _run_cli("tools/sre/incident_commander.py", list_args)
    mttr = _run_cli("tools/sre/incident_commander.py", ["--mttr"])
    return {"incidents": incidents, "mttr": mttr}


# ---------------------------------------------------------------------------
# Signature adapters (oss-fix-01)
#
# unified_server._register_lazy_tool dispatches every tool as handler(args: dict).
# These four registry entries pointed straight at domain functions taking several
# positional parameters, so each call raised TypeError. The adapters below unpack
# the args dict; the registry entries now point here.
# ---------------------------------------------------------------------------


def handle_canvas_link_design(args: dict) -> dict:
    """Link a canvas design to a canvas project."""
    try:
        from tools.canvas.orchestrator import link_design

        return link_design(
            project_id=str(args.get("project_id", "")),
            canvas_key=str(args.get("canvas_key", "")),
            design_id=str(args.get("design_id", "")),
        )
    except Exception as exc:
        logger.warning("handle_canvas_link_design: %s", exc)
        return {"error": str(exc)}


def handle_canvas_unlink_design(args: dict) -> dict:
    """Unlink a canvas design from a canvas project."""
    try:
        from tools.canvas.orchestrator import unlink_design

        return unlink_design(
            project_id=str(args.get("project_id", "")),
            canvas_key=str(args.get("canvas_key", "")),
        )
    except Exception as exc:
        logger.warning("handle_canvas_unlink_design: %s", exc)
        return {"error": str(exc)}


def handle_canvas_kg_rebuild(args: dict) -> dict:
    """Rebuild the knowledge graph for a canvas design."""
    try:
        from tools.canvas.kg_builder import rebuild_canvas_kg

        return rebuild_canvas_kg(
            canvas_key=str(args.get("canvas_key", "")),
            design_id=str(args.get("design_id", "")),
        )
    except Exception as exc:
        logger.warning("handle_canvas_kg_rebuild: %s", exc)
        return {"error": str(exc)}


def handle_mc_net_ai_assist(args: dict) -> dict:
    """Run the network-migration AI assist turn for a session."""
    try:
        from tools.migration_canvas.network_migration import ai_assist

        return ai_assist(
            session_id=str(args.get("session_id", "")),
            engineer_prompt=str(args.get("engineer_prompt", "")),
        )
    except Exception as exc:
        logger.warning("handle_mc_net_ai_assist: %s", exc)
        return {"error": str(exc)}


# ---------------------------------------------------------------------------
# Browser agent tools (oss-browse-03, seam 2 of 4)
# ---------------------------------------------------------------------------
# Thin adapters over tools.agent_toolkit._browser, which itself delegates to
# AgentBrowser/GuardedDriver. No scope, budget, or audit logic lives here — a
# third copy of that policy is a third thing to keep in sync, and oss-browse-01
# already had to unwind a second one.
#
# Every handler below is exercised by tests/mcp/test_registry_handler_coverage.py,
# which imports each TOOL_REGISTRY entry and asserts it resolves. That test is
# the reason oss-fix-01's silently-stubbed sandbox_execute cannot recur.


def handle_browser_navigate(args: dict) -> dict:
    """Navigate to a URL and return the indexed page state."""
    from tools.agent_toolkit import browser_navigate

    url = args.get("url")
    if not url:
        return {"error": "url is required", "status": "invalid_request"}
    return browser_navigate(url, run_id=args.get("run_id"))


def handle_browser_read_state(args: dict) -> dict:
    """Return the current page as indexed interactive elements."""
    from tools.agent_toolkit import browser_read_state

    return browser_read_state(
        screenshot=bool(args.get("screenshot", False)),
        run_id=args.get("run_id"),
    )


def handle_browser_click(args: dict) -> dict:
    """Click the element carrying the given index."""
    from tools.agent_toolkit import browser_click

    index = args.get("index")
    if index is None:
        return {"error": "index is required", "status": "invalid_request"}
    return browser_click(int(index), run_id=args.get("run_id"))


def handle_browser_type(args: dict) -> dict:
    """Type text into the element at the given index."""
    from tools.agent_toolkit import browser_type

    index, text = args.get("index"), args.get("text")
    if index is None or text is None:
        return {"error": "index and text are required", "status": "invalid_request"}
    return browser_type(
        int(index), str(text),
        clear=bool(args.get("clear", True)),
        enter=bool(args.get("enter", False)),
        run_id=args.get("run_id"),
    )


def handle_browser_screenshot(args: dict) -> dict:
    """Capture a screenshot under playwright/screenshots/."""
    from tools.agent_toolkit import browser_screenshot

    return browser_screenshot(name=args.get("name"), run_id=args.get("run_id"))


def handle_ace_ensure_sme(args: dict) -> dict:
    """MCP: ensure a team-capable subject-matter expert exists for a domain.

    Distinct from ``ace_persona_query``, which produces an ADVISORY-only persona
    (a SOUL.md identity for one-shot Q&A). A persona alone cannot be staffed onto
    an ACE team, so a cross-repo caller that generated one could ask it a
    question but never put it to work. ``ensure_sme`` produces both halves — the
    SOUL.md identity AND the executable role YAML — or neither.

    Resolution order: reuse a previously generated SME for the same normalised
    domain; else reuse a sufficiently similar role from the existing catalog
    rather than minting a near-duplicate; else generate.

    The returned ``role_id`` is safe to pass straight to ``ace_launch``'s
    ``role_ids``.
    """
    domain_description = str(args.get("domain_description") or "").strip()
    if not domain_description:
        return {"error": "domain_description is required"}

    bundle = args.get("capability_bundle") or None
    allow_reuse = args.get("allow_reuse", True)

    try:
        from tools.ace.sme_registry import ensure_sme
    except Exception as exc:  # noqa: BLE001
        return {"error": f"sme_registry unavailable: {exc}"}

    try:
        result = ensure_sme(
            domain_description,
            capability_bundle=bundle,
            allow_reuse=bool(allow_reuse),
        )
    except PermissionError as exc:
        # The generated role violated capability policy and was NOT written.
        return {"error": f"capability policy rejected the generated role: {exc}"}
    except Exception as exc:  # noqa: BLE001
        return {"error": str(exc)}

    return result.to_dict()


def handle_databridge_fetch(args: dict) -> dict:
    """MCP: read from an external SaaS connector, through the agent broker.

    The ONLY agent-facing route to DataBridge. Deliberately not a ToolRunner
    entry: that matches command strings exactly, so a parameterised data fetch
    cannot be usefully allowlisted there.

    Every call passes the broker's chain — air-gap interlock, per-agent
    authorization against args/databridge_agent_access.yaml, read-only
    enforcement, fail-closed outbound redaction of free-text filters, the
    egress guard in saas_base, and an audit row. A denial is returned as a
    result rather than raised, so an agent can reason about being refused.
    """
    from icdev.tools.databridge import broker

    connector = str(args.get("connector") or "").strip()
    table = str(args.get("table") or "").strip()
    if not connector or not table:
        return {"ok": False, "error": "connector and table are required"}

    outcome = broker.fetch(
        agent_id=str(args.get("agent_id") or "unknown"),
        connector=connector,
        table=table,
        filters=args.get("filters") or {},
        query=str(args.get("query") or ""),
        limit=int(args.get("limit") or broker.DEFAULT_MAX_ROWS),
        classification=str(args.get("classification") or "UNCLASSIFIED"),
    )
    return outcome.to_dict()


def handle_databridge_sources(args: dict) -> dict:
    """MCP: list the connectors and tables this agent may read.

    Lets an agent discover its own reach instead of probing and accumulating
    denials — probing is indistinguishable from an attack in an audit trail.
    """
    from icdev.tools.databridge import broker

    return {"sources": broker.list_available(str(args.get("agent_id") or ""))}


# ---------------------------------------------------------------------------
# Analyzer dispatch (anz-disp-01)
# ---------------------------------------------------------------------------
# One entry point for observables. Which analyzers exist is read from
# args/analyzer_contract.yaml, so declaring a new analyzer there exposes it
# through these two MCP tools with no handler and no registry change.


def handle_analyzer_dispatch(args: dict) -> dict:
    """MCP: fan an observable out to every analyzer that accepts its type.

    Returns one report per matched declaration, each taxonomy-tagged and
    status-carrying. ``partial`` is true when any analyzer timed out, raised,
    or could not run — the response never omits an analyzer that did not
    answer, because "timed out" and "found nothing" must not look alike.

    That invariant is why ``rate_limit_wait_seconds`` defaults to 0 here rather
    than blocking a gateway call: an analyzer that is out of quota is *reported*
    as ``rate_limited`` with ``retry_after_seconds``, so the caller can re-submit
    deliberately. Pass a positive value to queue for a slot instead. Neither
    path drops the analyzer.
    """
    try:
        from tools.analyzers.contract import ContractError, UnknownObservableType
        from tools.analyzers.dispatch import dispatch

        observable_type = str(args.get("observable_type") or "").strip()
        if not observable_type:
            return {"error": "observable_type is required"}
        if "value" not in args or args.get("value") is None:
            return {"error": "value is required"}

        context = args.get("context") or {}
        if not isinstance(context, dict):
            return {"error": "context must be an object"}

        kinds = ("analyzer", "responder") if args.get("include_responders") else ("analyzer",)
        timeout = args.get("timeout_seconds")

        try:
            rate_limit_wait = float(args.get("rate_limit_wait_seconds") or 0.0)
        except (TypeError, ValueError):
            return {"error": "rate_limit_wait_seconds must be a number"}

        try:
            result = dispatch(
                observable_type,
                args["value"],
                context=context,
                kinds=kinds,
                analyzers=args.get("analyzers") or None,
                timeout_seconds=int(timeout) if timeout else None,
                rate_limit_wait_seconds=rate_limit_wait,
            )
        except UnknownObservableType as exc:
            # Name the legal values rather than returning an empty report set,
            # which would read as "no analyzer applies to this observable".
            from tools.analyzers.contract import observable_types

            return {"error": str(exc), "observable_types": list(observable_types())}
        except ContractError as exc:
            return {"error": f"analyzer contract is invalid: {exc}"}

        return result.to_dict()
    except Exception as exc:
        logger.warning("handle_analyzer_dispatch: %s", exc)
        return {"error": str(exc)}


def handle_analyzer_capabilities(args: dict) -> dict:
    """MCP: the observable vocabulary and which analyzers accept each type.

    A caller needs this to know what analyzer_dispatch will accept. Derived
    from the contract, so a newly declared analyzer appears here immediately.
    """
    try:
        from tools.analyzers.contract import UnknownObservableType
        from tools.analyzers.dispatch import capabilities

        observable_type = str(args.get("observable_type") or "").strip() or None
        try:
            return capabilities(observable_type)
        except UnknownObservableType as exc:
            from tools.analyzers.contract import observable_types

            return {"error": str(exc), "observable_types": list(observable_types())}
    except Exception as exc:
        logger.warning("handle_analyzer_capabilities: %s", exc)
        return {"error": str(exc)}


# ── ICDEV™ Studio — headless run control (hgx-cx-03) ────────────────────────
#
# The four pre-existing studio_* tools are all reads: a workflow can be listed
# and its palette inspected over MCP, but not STARTED. These three close that
# gap, so an agent can drive a durable graph run the same way the dashboard
# does — through the same workflow_runner public API, not a second engine.

#: Ceiling on ``wait_seconds``. A run parked on a human approval gate would
#: otherwise hold an MCP call open for the gate's full 24h window and starve the
#: server; past this the caller polls with studio_run_status instead.
_STUDIO_RUN_MAX_WAIT = 900.0


def _studio_wait_seconds(args: dict) -> float:
    """Clamp the caller's requested wait into [0, _STUDIO_RUN_MAX_WAIT]."""
    try:
        requested = float(args.get("wait_seconds") or 0)
    except (TypeError, ValueError):
        return 0.0
    return max(0.0, min(requested, _STUDIO_RUN_MAX_WAIT))


def handle_studio_run_start(args: dict) -> dict:
    """MCP: start a Studio workflow run and report it.

    Returns as soon as the run row exists unless ``wait_seconds`` is given. The
    worker is a daemon thread in the MCP server process, so an unwaited run
    keeps executing after this call returns — and if the server dies mid-run,
    studio_run_resume picks the run back up.
    """
    try:
        from tools.studio import workflow_runner

        workflow_id = str(args.get("workflow_id") or "").strip()
        if not workflow_id:
            return {"error": "workflow_id is required"}

        inputs = args.get("inputs")
        if inputs is not None and not isinstance(inputs, dict):
            return {"error": f"inputs must be a JSON object, not {type(inputs).__name__}"}

        run_id = workflow_runner.start_run(
            workflow_id,
            project_id=str(args.get("project_id") or "default"),
            inputs=inputs,
        )
        wait = _studio_wait_seconds(args)
        if wait:
            workflow_runner.wait_for_run(run_id, wait)
        return workflow_runner.run_report(run_id)
    except ValueError as exc:
        # Unknown workflow id — a caller error, not a server fault.
        return {"error": str(exc)}
    except Exception as exc:
        logger.warning("handle_studio_run_start: %s", exc)
        return {"error": str(exc)}


def handle_studio_run_status(args: dict) -> dict:
    """MCP: report a Studio run and its steps.

    Each step carries its ``step_run_id`` — the handle an approver needs to
    clear a gate parked at ``awaiting_approval``.
    """
    try:
        from tools.studio import workflow_runner

        run_id = str(args.get("run_id") or "").strip()
        if not run_id:
            return {"error": "run_id is required"}
        return workflow_runner.run_report(run_id)
    except Exception as exc:
        logger.warning("handle_studio_run_status: %s", exc)
        return {"error": str(exc)}


def handle_studio_run_resume(args: dict) -> dict:
    """MCP: re-attach a worker to a run left mid-flight and continue it.

    Steps already recorded success/approved/skipped are replayed rather than
    re-executed, and a gate parked before the interruption keeps its
    step_run_id — so an approval issued earlier still resolves it.
    """
    try:
        from tools.studio import workflow_runner

        run_id = str(args.get("run_id") or "").strip()
        if not run_id:
            return {"error": "run_id is required"}
        if not workflow_runner.resume_run(run_id):
            return {
                "error": (
                    "Run is unknown, already finished, or a live worker already "
                    "owns it"
                ),
                "run_id": run_id,
                "resumable_statuses": list(workflow_runner.RESUMABLE_RUN_STATUSES),
            }
        wait = _studio_wait_seconds(args)
        if wait:
            workflow_runner.wait_for_run(run_id, wait)
        return workflow_runner.run_report(run_id)
    except Exception as exc:
        logger.warning("handle_studio_run_resume: %s", exc)
        return {"error": str(exc)}


# ---------------------------------------------------------------------------
# Agent detection (AGOV / DET, agov-det-07)
#
# Pattern A: direct import of the CLI's own functions, so the MCP surface and
# the operator CLI cannot drift into two evaluators with two answers.
# ---------------------------------------------------------------------------


def _agov_rules_dir(args: dict):
    """Resolve an optional rules_dir. ``None`` means the packaged default."""
    raw = str(args.get("rules_dir") or "").strip()
    return Path(raw) if raw else None


def handle_agent_detect_list_rules(args: dict) -> dict:
    """Catalog the loaded detection rules, with the files that were skipped."""
    try:
        from tools.agent_detect import rules as rules_mod

        rules_dir = _agov_rules_dir(args)
        if rules_dir is not None and not rules_dir.is_dir():
            return {"error": f"not a directory: {rules_dir}"}
        ruleset = rules_mod.load_rules(rules_dir, refresh=True)
        catalog = [r.to_dict() for r in ruleset.rules]
        return {
            "directory": ruleset.directory,
            "count": len(catalog),
            "enabled": sum(1 for r in catalog if r["enabled"]),
            "enforce_declared": sum(1 for r in catalog if r["enforce"]),
            "sequence_rules": sum(1 for r in catalog if r["kind"] == "sequence"),
            "rules": catalog,
            "errors": [e.to_dict() for e in ruleset.errors],
            "note": (
                "A finding is a RULE MATCH AND NOT PROOF OF EXECUTION. "
                "`enforce: true` blocks only from the enforcement directory."
            ),
        }
    except Exception as exc:  # noqa: BLE001
        logger.warning("handle_agent_detect_list_rules: %s", exc)
        return {"error": str(exc)}


def handle_agent_detect_check_rules(args: dict) -> dict:
    """Validate a rule directory. ``ok`` is false when any rule does not compile."""
    try:
        from tools.agent_detect import cli as agov_cli

        rules_dir = _agov_rules_dir(args)
        if rules_dir is not None and not rules_dir.is_dir():
            return {"ok": False, "error": f"not a directory: {rules_dir}"}
        # Reuse the CLI verb rather than re-deriving "valid": a second
        # definition of validity is a second thing to keep in step.
        namespace = argparse.Namespace(
            rules_dir=str(rules_dir) if rules_dir else None, json=True
        )
        payload = _capture_json(agov_cli.cmd_check, namespace)
        return payload
    except Exception as exc:  # noqa: BLE001
        logger.warning("handle_agent_detect_check_rules: %s", exc)
        return {"ok": False, "error": str(exc)}


def handle_agent_detect_scan_session(args: dict) -> dict:
    """Evaluate the rules against one session's stored events."""
    session_id = str(args.get("session_id") or "").strip()
    if not session_id:
        return {"error": "session_id is required"}
    try:
        from tools.agent_detect import cli as agov_cli

        rules_dir = _agov_rules_dir(args)
        try:
            limit = int(args.get("limit", 500))
        except (TypeError, ValueError):
            limit = 500
        namespace = argparse.Namespace(
            rules_dir=str(rules_dir) if rules_dir else None,
            session=session_id,
            limit=limit,
            record=bool(args.get("record", False)),
            json=True,
        )
        return _capture_json(agov_cli.cmd_scan, namespace)
    except Exception as exc:  # noqa: BLE001
        logger.warning("handle_agent_detect_scan_session: %s", exc)
        return {"error": str(exc)}


def _capture_json(verb, namespace) -> dict:
    """Run a CLI verb in --json mode and return its payload as a dict.

    The verbs print rather than return so the CLI stays a CLI; capturing stdout
    keeps ONE implementation of each verb instead of a parallel MCP copy that
    drifts. The exit code is preserved as ``exit_code`` because for --check it
    IS the result.
    """
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        code = verb(namespace)
    text = buffer.getvalue().strip()
    try:
        payload = json.loads(text) if text else {}
    except json.JSONDecodeError:
        return {"error": "verb did not emit JSON", "output": text[:2000]}
    if isinstance(payload, dict):
        payload["exit_code"] = code
    return payload
# AGOV CASE — agent-session forensics (agov-case-04)
# ---------------------------------------------------------------------------
# Pattern A (direct import): the three modules already return JSON-serializable
# dicts, so a subprocess wrapper would only add a process and a parse.


def handle_case_timeline(args: dict) -> dict:
    """MCP: ordered timeline for one agent session."""
    try:
        from tools.agent_case.session_timeline import build_timeline

        session_id = str(args.get("session_id") or "").strip()
        if not session_id:
            return {"error": "session_id is required"}
        return build_timeline(
            session_id,
            since=args.get("since"),
            until=args.get("until"),
            limit=args.get("limit"),
        )
    except Exception as exc:
        logger.warning("handle_case_timeline: %s", exc)
        return {"error": str(exc)}


def handle_case_build(args: dict) -> dict:
    """MCP: write a session out as a portable, SHA-256-manifested case bundle."""
    try:
        from tools.agent_case.case_bundler import build_case_bundle

        session_id = str(args.get("session_id") or "").strip()
        out_dir = str(args.get("out_dir") or "").strip()
        if not session_id:
            return {"error": "session_id is required"}
        if not out_dir:
            return {"error": "out_dir is required"}
        return build_case_bundle(
            session_id,
            out_dir,
            since=args.get("since"),
            until=args.get("until"),
            limit=args.get("limit"),
            overwrite=bool(args.get("force")),
        )
    except Exception as exc:
        logger.warning("handle_case_build: %s", exc)
        return {"error": str(exc)}


def handle_case_verify(args: dict) -> dict:
    """MCP: verify a case bundle and name which records failed which layer.

    The report's ``exit_code`` is carried through rather than collapsed to a
    boolean: 2 ("could not be verified") must stay distinguishable from 0
    ("verified clean"), which is the whole point of the verifier's contract.
    """
    try:
        from tools.agent_case.bundle_verifier import verify_bundle

        bundle_dir = str(args.get("bundle_dir") or "").strip()
        if not bundle_dir:
            return {"error": "bundle_dir is required"}
        layers = args.get("layers") or None
        return verify_bundle(bundle_dir, secret=args.get("secret"), layers=layers)
    except Exception as exc:
        logger.warning("handle_case_verify: %s", exc)
        return {"error": str(exc)}


# ---------------------------------------------------------------------------
# conformance (icx-cnf-01)
# ---------------------------------------------------------------------------


def handle_feature_conformance(args: dict) -> dict:
    """MCP: the feature-conformance report, optionally narrowed to a feature or rule.

    Pattern A. Reads the committed snapshot rather than re-running the audit,
    which probes the whole url_map in a subprocess; ``--check`` keeps the
    snapshot fresh.
    """
    try:
        from tools.conformance.feature_audit import RULES, load_snapshot

        report = load_snapshot()
        feature = str(args.get("feature") or "").strip()
        rule = str(args.get("rule") or "").strip()
        if rule and rule not in RULES:
            return {"error": f"unknown rule {rule!r}; one of {list(RULES)}"}
        features = report["features"]
        if feature:
            features = [f for f in features if f["key"] == feature]
            if not features:
                return {"error": f"unknown feature {feature!r}"}
        rules = [rule] if rule else list(RULES)
        out = []
        for f in features:
            cells = {r: f["cells"][r] for r in rules
                     if not args.get("gaps_only") or f["cells"][r]["gaps"]}
            out.append({"key": f["key"], "label": f["label"], "component": f["component"],
                        "cells": cells})
        return {
            "classification": CORTEX_CLASSIFICATION,
            "summary": report["summary"],
            "enforcement": report["enforcement"],
            "features": out,
            "config_errors": report["config_errors"],
            "stale_reasons": report["stale_reasons"],
            "source": report["source"],
        }
    except Exception as exc:
        logger.warning("handle_feature_conformance: %s", exc)
        return {"error": str(exc)}


# ---------------------------------------------------------------------------
# console reads (icx-cnf-05) — Cortex, ACE, Co-Workers
# ---------------------------------------------------------------------------
# Each handler returns the same read model the console page renders
# (tools/cortex/console.py for Cortex), so an agent and a person see one answer.
# None writes, calls a model or runs the TRUST chain.


def _cortex_read(fn, *args, **kwargs) -> dict:
    try:
        out = fn(*args, **kwargs)
        out = dict(out)
        out.setdefault("classification", CORTEX_CLASSIFICATION)
        return out
    except Exception as exc:  # noqa: BLE001 — a read reports its fault, never raises
        logger.warning("%s: %s", getattr(fn, "__name__", "cortex read"), exc)
        return {"error": str(exc)}


def handle_cortex_pmo_status(args: dict) -> dict:
    """MCP: what the PMO verbs registered against one opportunity, and the verb catalog."""
    from tools.cortex.console import pmo_status

    return _cortex_read(pmo_status, str(args.get("opportunity_id") or ""))


def handle_cortex_intake_sessions(args: dict) -> dict:
    """MCP: bridge-created RICOAS intake sessions, whitelisted fields only."""
    from tools.cortex.console import intake_sessions

    return _cortex_read(intake_sessions, tenant_id=str(args.get("tenant_id") or ""),
                        limit=args.get("limit", 50))


def handle_cortex_trust_chain(args: dict) -> dict:
    """MCP: the TRUST chain's configuration and its gates' outcomes (read-only govern)."""
    from tools.cortex.console import trust_chain

    try:
        hours = int(args.get("window_hours") or 24)
    except (TypeError, ValueError):
        hours = 24
    return _cortex_read(trust_chain, max(1, min(hours, 24 * 30)))


def handle_cortex_findings_list(args: dict) -> dict:
    """MCP: persisted resolution findings and why an empty set is empty."""
    from tools.cortex.console import findings

    return _cortex_read(findings, tenant_id=str(args.get("tenant_id") or "default"),
                        finding_type=args.get("finding_type") or None,
                        entity=str(args.get("entity") or ""), limit=args.get("limit", 50))


def handle_cortex_metrics(args: dict) -> dict:
    """MCP: the cortex_audit governance/usage/spend rollup."""
    from tools.cortex.console import metrics

    return _cortex_read(metrics, args.get("window_hours", 24))


def handle_cortex_agent_launches(args: dict) -> dict:
    """MCP: governed cortex.agent calls from the audit trail."""
    from tools.cortex.console import agent_launches

    return _cortex_read(agent_launches, args.get("limit", 25))


def handle_cortex_service_keys(args: dict) -> dict:
    """MCP: service keys without hash or prefix, and the scope vocabulary."""
    from tools.cortex.console import service_keys

    return _cortex_read(service_keys, include_prefix=False)


def handle_cortex_airgap_posture(args: dict) -> dict:
    """MCP: air-gap switch, exclusions and the readiness invariant."""
    from tools.cortex.console import airgap_posture

    return _cortex_read(airgap_posture)


def handle_ace_checkpoints(args: dict) -> dict:
    """MCP: pending HITL checkpoints of one ACE instance, and a suggestion's state."""
    instance_id = str(args.get("instance_id") or "").strip()
    if not instance_id:
        return {"error": "instance_id is required"}
    try:
        from icdev.tools.llm.agent_hitl import get_pending_hitl

        out = {"classification": CORTEX_CLASSIFICATION, "instance_id": instance_id,
               "checkpoints": get_pending_hitl(instance_id)}
        out["count"] = len(out["checkpoints"])
        suggestion_id = str(args.get("suggestion_id") or "").strip()
        if suggestion_id:
            from icdev.tools.ace import chat_trigger

            proposal = chat_trigger.get_proposal(suggestion_id)
            out["suggestion"] = None if not proposal else {
                "suggestion_id": proposal.get("id"),
                "state": proposal.get("state"),
                "instance_id": proposal.get("instance_id") or "",
                "expired": chat_trigger.is_expired(proposal),
                "created_at": proposal.get("created_at") or "",
            }
        return out
    except Exception as exc:  # noqa: BLE001 — a read reports its fault, never raises
        logger.warning("handle_ace_checkpoints: %s", exc)
        return {"error": str(exc)}


def handle_ace_events(args: dict) -> dict:
    """MCP: the ACE event feed, pending count and derived topics (icx-ace-01)."""
    try:
        from icdev.tools.ace import event_log

        try:
            limit = max(1, min(int(args.get("limit") or 50), 200))
        except (TypeError, ValueError):
            limit = 50
        results = event_log.get_recent_results(limit=limit)
        return {"classification": CORTEX_CLASSIFICATION, "pending": event_log.pending_count(),
                "results": results, "count": len(results),
                "topics": event_log.dispatch_topics()}
    except Exception as exc:  # noqa: BLE001 — a read reports its fault, never raises
        logger.warning("handle_ace_events: %s", exc)
        return {"error": "the event log cannot be read", "detail": str(exc)}


def handle_ace_auto_dispatch_grants(args: dict) -> dict:
    """MCP: ACE auto-dispatch eligibility, grants and stop-all (icx-ace-01)."""
    try:
        from icdev.tools.ace import auto_dispatch

        grants = auto_dispatch.grants(include_closed=not bool(args.get("live_only")))
        return {"classification": CORTEX_CLASSIFICATION,
                "eligible": auto_dispatch.eligible(), "grants": grants, "count": len(grants),
                "stop_all": auto_dispatch.stop_all_state(),
                "decide_at": "/coworker (Auto-dispatch panel)"}
    except Exception as exc:  # noqa: BLE001
        logger.warning("handle_ace_auto_dispatch_grants: %s", exc)
        return {"error": "the auto-dispatch grants cannot be read", "detail": str(exc)}


def handle_coworkers_roster(args: dict) -> dict:
    """MCP: the Co-Workers roster (personas and ACE roles)."""
    try:
        from tools.coworkers.registry import list_coworkers

        kind = str(args.get("kind") or "").strip()
        roster = [c.to_dict() for c in list_coworkers()]
        counts = {"persona": sum(1 for c in roster if c["kind"] == "persona"),
                  "ace": sum(1 for c in roster if c["kind"] == "ace")}
        if kind:
            roster = [c for c in roster if c["kind"] == kind]
        return {"classification": CORTEX_CLASSIFICATION, "coworkers": roster,
                "count": len(roster), "counts": counts}
    except Exception as exc:  # noqa: BLE001 — a read reports its fault, never raises
        logger.warning("handle_coworkers_roster: %s", exc)
        return {"error": str(exc)}


# ---------------------------------------------------------------------------
# modernisation (icx-mdz-01) — reads only; every decision is a person's step
# ---------------------------------------------------------------------------


def _app_id(args: dict) -> str:
    return str(args.get("app_id") or "").strip()


def _mdz_agent():
    """icx-sec-03: an agent through MCP reads modernisation records as a reader in NO org
    (``governance.agent_reader``): a legacy application is its project's tenant's, so an agent sees none."""
    from tools.twin_core.governance import agent_reader

    return agent_reader("modernisation")


def _mdz_held(handler):
    """A tool naming an application the agent may not see is run on one that does not exist, and the caller's id is
    put back in the answer: a hidden application answers exactly as an unknown one (icx-sec-03)."""
    import functools

    @functools.wraps(handler)
    def wrapper(args: dict) -> dict:
        import json as _json

        from tools.modernization import visibility

        app_id = _app_id(args or {})
        if not app_id or visibility.legacy_app_visible(app_id, _mdz_agent()):
            return handler(args)
        fake = visibility.stand_in()
        out = handler({**(args or {}), "app_id": fake})
        return _json.loads(_json.dumps(out, default=str).replace(fake, _json.dumps(app_id)[1:-1]))
    return wrapper


@_mdz_held
def handle_modernisation_seven_r(args: dict) -> dict:
    """MCP: 7R assessments and the strategy a person recorded for each (a proposal to ICDEV[OS])."""
    try:
        from tools.db.storage import get_canvas_connection
        from tools.modernization import decisions

        limit = max(1, min(int(args.get("limit") or 50), 200))
        app_id = _app_id(args)
        conn = get_canvas_connection()
        try:
            sql = ("SELECT id, legacy_app_id, recommended_strategy, rehost_score, replatform_score, "
                   "refactor_score, rearchitect_score, repurchase_score, retire_score, retain_score, "
                   "ato_impact, risk_score, assessed_at, evidence FROM migration_assessments")
            params: tuple = ()
            if app_id:
                sql += " WHERE legacy_app_id = %s"
                params = (app_id,)
            rows = conn.execute(sql + " ORDER BY assessed_at DESC, id", params).fetchall()
        finally:
            conn.close()
        from tools.modernization import plan_gate, visibility

        # icx-sec-03: only the assessments the agent may see, filtered before the limit is applied.
        seen = visibility.visible_ids("assessment", [r[0] for r in rows], _mdz_agent())
        rows = [r for r in rows if str(r[0]) in seen][:limit]
        from tools.modernization.seven_r_assessor import summarise

        cols = ("id", "legacy_app_id", "recommended_strategy", "rehost", "replatform", "refactor",
                "rearchitect", "repurchase", "retire", "retain", "ato_impact", "risk_score", "assessed_at",
                "evidence")
        out = []
        for r in rows:
            row = dict(zip(cols, tuple(r)))
            seen = summarise({"id": row["id"], "legacy_app_id": row["legacy_app_id"],
                              "recommended_strategy": row["recommended_strategy"], "evidence": row["evidence"],
                              **{f"{k}_score": row[k] for k in decisions.STRATEGIES}})
            out.append({"id": row["id"], "legacy_app_id": row["legacy_app_id"],
                        "recommended_strategy": row["recommended_strategy"],
                        "scores": {k: row[k] for k in decisions.STRATEGIES},
                        # icx-mdz-02: what the recommendation rests on, by strategy
                        "confidence": seen["confidence"], "min_confidence": seen["min_confidence"],
                        "recommendation": seen["recommendation"], "not_assessable": seen["not_assessable"],
                        "strategies": {k: {f: v.get(f) for f in ("score", "confidence", "assessable", "unmeasured")}
                                       for k, v in (seen["strategies"] or {}).items()},
                        "method": seen["method"],
                        "ato_impact": row["ato_impact"], "risk_score": row["risk_score"],
                        "assessed_at": str(row["assessed_at"] or "")})
        recs = decisions.decided(decisions.TEMPLATE_7R, [a["id"] for a in out])
        for a in out:
            a["strategy_record"] = decisions.strategy_record(recs.get(a["id"]))
        try:
            refused, refused_error = plan_gate.refusals([app_id] if app_id else None, limit=limit), None
            mine = visibility.visible_app_keys([r["application"] for r in refused], _mdz_agent())
            refused = [r for r in refused if r["application"] in mine]
        except Exception as exc:  # noqa: BLE001 -- unreadable is said, never "none refused"
            refused, refused_error = None, str(exc)
        return {"classification": CORTEX_CLASSIFICATION, "assessments": out, "count": len(out),
                "record_means": decisions.SEVEN_R_BINDING, "record_at": "/migration (Record strategy)",
                "confidence_means": ("the share of a strategy's criterion weight that was measured; an unmeasured "
                                     "criterion is left out of the score, and only a strategy at or above "
                                     "min_confidence is recommended"),
                "plan_refusals": refused, "plan_refusals_error": refused_error}
    except Exception as exc:  # noqa: BLE001 — a read reports its fault, never raises
        logger.warning("handle_modernisation_seven_r: %s", exc)
        return {"error": str(exc)}


def handle_aiify_promotions(args: dict) -> dict:
    """MCP: AI-Ify scans, one scan's opportunities and roadmap, and every promotion decision with its step."""
    try:
        import json as _json

        from tools.aiify.db.init_db import get_connection as aiify_connection
        from tools.modernization import decisions

        conn = aiify_connection()
        try:
            scans = [dict(r) for r in conn.execute(
                "SELECT scan_id, input_type, input_ref, total_files, total_loc, status, created_at "
                "FROM aiify_scans ORDER BY created_at DESC LIMIT 20").fetchall()]
            scan_id = args.get("scan_id") or (scans[0]["scan_id"] if scans else None)
            opps, roadmap = [], None
            if scan_id is not None:
                opps = [dict(r) for r in conn.execute(
                    "SELECT o.opportunity_id, o.module_path, o.function_name, o.pattern_type, o.ai_paradigm, "
                    "s.composite_score, s.verdict, s.ai_readiness FROM aiify_opportunities o "
                    "LEFT JOIN aiify_scores s ON s.opportunity_id = o.opportunity_id WHERE o.scan_id = %s "
                    "ORDER BY s.composite_score DESC", (int(scan_id),)).fetchall()]
                rm = conn.execute("SELECT roadmap_id, title, phases, total_effort_days FROM aiify_roadmaps "
                                  "WHERE scan_id = %s ORDER BY created_at DESC LIMIT 1", (int(scan_id),)).fetchone()
                if rm:
                    roadmap = dict(rm)
                    try:
                        phases = _json.loads(roadmap.get("phases") or "[]")
                    except (TypeError, ValueError):
                        phases = roadmap.get("phases") or []
                    roadmap["phases"] = [{"phase_id": p.get("phase_id"), "label": p.get("label"),
                                          "opportunities": len(p.get("opportunities") or [])}
                                         for p in phases if isinstance(p, dict)]
            rows = [dict(r) for r in conn.execute(
                "SELECT id, source_type, source_id, phase_id, decision, reason, actor, decided_at "
                "FROM aiify_hitl_decisions ORDER BY id DESC LIMIT 200").fetchall()]
        finally:
            conn.close()
        # icx-sec-03: a promotion decision is its decider's org's (visibility.aiify_visible); an agent, in no org,
        # sees none -- never another org's actor or reason.
        from tools.modernization.visibility import aiify_visible

        agent = _mdz_agent()
        rows = [d for d in rows if aiify_visible(str(d.get("source_type") or ""), str(d.get("source_id") or ""),
                                                 str(d.get("actor") or ""), agent)]
        steps = decisions.decided(decisions.TEMPLATE_AIIFY_PROMOTE)
        for d in rows:
            step = steps.get(f"{d['source_type']}:{d['source_id']}")
            d["decided_at"] = str(d.get("decided_at") or "")
            d["decision_step"] = ({"step_id": step["step_id"], "by": step["actor"], "at": step["created_at"]}
                                  if step else None)
        return {"classification": CORTEX_CLASSIFICATION, "scans": [{**s, "created_at": str(s["created_at"] or "")}
                                                                    for s in scans],
                "scan_id": scan_id, "opportunities": opps, "roadmap": roadmap, "decisions": rows,
                "decide_at": "/ai-ify (Review & Approve; decl-wft-mdz-aiify-promote)"}
    except Exception as exc:  # noqa: BLE001
        logger.warning("handle_aiify_promotions: %s", exc)
        return {"error": str(exc)}


def handle_processify_observed_drafts(args: dict) -> dict:
    """MCP: Process-Ify observed drafts and their review state."""
    try:
        from tools.workflow_canvas.observed_processify import list_drafts

        drafts = list_drafts(state=str(args.get("state") or "").strip() or None)
        return {"classification": CORTEX_CLASSIFICATION, "drafts": drafts, "count": len(drafts),
                "decide_at": "/workflow-canvas/processify (decl-wft-mdz-processify-observed-approve)"}
    except Exception as exc:  # noqa: BLE001
        logger.warning("handle_processify_observed_drafts: %s", exc)
        return {"error": str(exc)}


@_mdz_held
def handle_modernisation_waves_jobs(args: dict) -> dict:
    """MCP: one application's waves and CAM refactor jobs with their reviews."""
    app_id = _app_id(args)
    if not app_id:
        return {"error": "app_id is required"}
    try:
        from tools.db.storage import get_connection
        from tools.migration_canvas.modernisation import refactor_jobs
        from tools.modernization import app_wave_planner

        conn = get_connection()
        try:
            waves = app_wave_planner.report(app_id, conn)
        finally:
            conn.close()
        return {"classification": CORTEX_CLASSIFICATION, "app_id": app_id, "waves": waves,
                "refactor": refactor_jobs(app_id),
                "decide_at": "/migration-canvas/modernisation (decl-wft-mdz-cam-refactor-approve)"}
    except ValueError as exc:
        return {"error": str(exc)}
    except Exception as exc:  # noqa: BLE001
        logger.warning("handle_modernisation_waves_jobs: %s", exc)
        return {"error": str(exc)}


@_mdz_held
def handle_modernisation_wave_schedule(args: dict) -> dict:
    """MCP (icx-mdz-05): one application's waves with their estimates and, only from a team capacity a person declared
    and reviewed at its digest, their dates; else why none (unmeasured). Read-only: reviews nothing, dates nothing."""
    app_id = _app_id(args)
    if not app_id:
        return {"error": "app_id is required"}
    try:
        from tools.db.storage import get_connection
        from tools.modernization import app_wave_planner

        conn = get_connection()
        try:
            rep = app_wave_planner.report(app_id, conn)
        finally:
            conn.close()
        return {"classification": CORTEX_CLASSIFICATION, "app_id": app_id, "schedule": rep["schedule"],
                "waves": [{k: w.get(k) for k in ("id", "wave_number", "name", "depends_on", "estimated_hours",
                                                 "starts", "ends", "undated") if w.get(k) is not None}
                          for w in rep["waves"]],
                "decide_at": "/migration-canvas/modernisation (decl-wft-mdz-capacity-review)"}
    except ValueError as exc:
        return {"error": str(exc)}
    except Exception as exc:  # noqa: BLE001
        logger.warning("handle_modernisation_wave_schedule: %s", exc)
        return {"error": str(exc)}


@_mdz_held
def handle_modernisation_survivor_ivv(args: dict) -> dict:
    """MCP (icx-mdz-06): one application's latest survivor IV&V result -- each area pass/fail/unverified with its
    findings and evidence digests, the tool version and date -- its independent sign-off, who may not sign it, and
    what the bundle carries. Read-only: runs no IV&V and signs nothing."""
    app_id = _app_id(args)
    if not app_id:
        return {"error": "app_id is required"}
    try:
        from tools.db.storage import get_connection
        from tools.modernization import survivor_ivv

        conn = get_connection()
        try:
            survivor_ivv.application(app_id, conn)
            rep = survivor_ivv.report(app_id, conn)
        finally:
            conn.close()
        r = rep["result"]
        return {"classification": CORTEX_CLASSIFICATION, "app_id": app_id,
                "result": None if r is None else {
                    **{k: r.get(k) for k in ("digest", "assessed_at", "expires_at", "tool", "tool_version",
                                             "recommendation", "overall_score", "critical_findings", "conditions",
                                             "target", "subject")},
                    "areas": [{k: a[k] for k in ("code", "name", "status", "score", "why", "findings")}
                              | {"evidence": {q["id"]: q["evidence_digest"] for q in a["requirements"]}}
                              for a in r["areas"]],
                    "findings": r.get("findings") or []},
                "signoff": rep["signoff"], "separate_from": rep["separate_from"],
                "bundle": {"carried": rep["bundle"]["section"] is not None, "reason": rep["bundle"]["reason"]},
                "run_with": rep["run_with"],
                "decide_at": "/migration-canvas/modernisation (decl-wft-mdz-survivor-ivv-signoff)"}
    except ValueError as exc:
        return {"error": str(exc)}
    except Exception as exc:  # noqa: BLE001
        logger.warning("handle_modernisation_survivor_ivv: %s", exc)
        return {"error": str(exc)}


@_mdz_held
def handle_modernisation_cloud_native(args: dict) -> dict:
    """MCP: one application's cloud-native jobs and the cloud_native section the exporter would carry."""
    app_id = _app_id(args)
    if not app_id:
        return {"error": "app_id is required"}
    try:
        from tools.migration_canvas.modernisation import cloud_native

        return {"classification": CORTEX_CLASSIFICATION, **cloud_native(app_id)}
    except Exception as exc:  # noqa: BLE001
        logger.warning("handle_modernisation_cloud_native: %s", exc)
        return {"error": str(exc)}


@_mdz_held
def handle_modernisation_bundle(args: dict) -> dict:
    """MCP: the icos-apptwin/v1 bundle the exporter would assemble, previewed; nothing is written."""
    app_id = _app_id(args)
    if not app_id:
        return {"error": "app_id is required"}
    try:
        from tools.migration_canvas.modernisation import bundle_preview

        return {"classification": CORTEX_CLASSIFICATION, **bundle_preview(app_id)}
    except ValueError as exc:
        return {"error": str(exc)}
    except Exception as exc:  # noqa: BLE001
        logger.warning("handle_modernisation_bundle: %s", exc)
        return {"error": str(exc)}


@_mdz_held
def handle_modernisation_features(args: dict) -> dict:
    """MCP: one legacy application's features and processes, derived without a model (icx-mdz-03): evidence,
    capability hints, step signatures and each process's review. Read-only: writes and reviews nothing."""
    app_id = _app_id(args)
    if not app_id:
        return {"error": "app_id is required"}
    try:
        from tools.migration_canvas.modernisation import features

        return {"classification": CORTEX_CLASSIFICATION, **features(app_id),
                "review_means": "a person confirms or rejects a process at its signature digest on "
                                "/migration-canvas/modernisation (decl-wft-mdz-process-review); a hint is never a "
                                "capability mapping"}
    except ValueError as exc:
        return {"error": str(exc)}
    except Exception as exc:  # noqa: BLE001
        logger.warning("handle_modernisation_features: %s", exc)
        return {"error": str(exc)}


# ---------------------------------------------------------------------------
# platform model (icx-cnf-04)
# ---------------------------------------------------------------------------


def handle_platform_model_trace(args: dict) -> dict:
    """MCP: ICDEV's platform model as requirement -> element -> code -> test, per feature.

    Pattern A. By default reads ``args/platform_model`` and checks every cited
    test and code path against the repository (no database). ``seeded`` reads
    the digital thread ``tools/mbse/platform_model.py --seed`` wrote instead; an
    unseeded thread says so rather than reading as clean.
    """
    try:
        from tools.mbse.platform_model import trace, validate

        feature = str(args.get("feature") or "").strip() or None
        if args.get("seeded"):
            result = trace(feature=feature)
            result["classification"] = CORTEX_CLASSIFICATION
            return result
        report = validate()
        features = report["features"]
        if feature:
            if feature not in features:
                return {"error": f"unknown feature {feature!r}"}
            features = {feature: features[feature]}
        return {
            "classification": CORTEX_CLASSIFICATION,
            "ok": report["ok"],
            "summary": report["summary"],
            "features": features,
            "gaps": [g for g in report["gaps"]
                     if not feature or feature in g["features"].split(", ")],
            "errors": report["errors"],
            "source": "args/platform_model",
        }
    except Exception as exc:
        logger.warning("handle_platform_model_trace: %s", exc)
        return {"error": str(exc)}


# ---------------------------------------------------------------------------
# declared decisions (icx-cnf-02)
# ---------------------------------------------------------------------------


def handle_workflow_decision_steps(args: dict) -> dict:
    """MCP: declared decision templates and the steps ledger. Read-only.

    An agent sees what waits for a person and who holds it. It cannot decide:
    there is no tool for that, by design.
    """
    try:
        from tools.workflow_hitl import declared

        status = str(args.get("status") or "").strip()
        if status and status not in ("pending", "decided", "spent", "withdrawn"):
            return {"error": f"unknown status {status!r}"}
        templates = []
        for tid, tmpl in sorted(declared.load_templates().items()):
            stage = declared.manual_stage(tmpl)
            templates.append({"id": tid, "name": tmpl.get("name", ""),
                              "decides": tmpl.get("decides") or [], "stage": stage["name"],
                              "role": stage["role"], "holders": stage.get("holders") or []})
        # An agent is in no org (icx-sec-02): it sees the steps of platform registers only, by each template's
        # declared item rule -- never another tenant's step, its subject or who decided it.
        from tools.twin_core.governance import agent_reader

        steps = declared.list_steps(status=status, limit=int(args.get("limit") or 100),
                                    reader=agent_reader("workflow_decision_steps"))
        return {"classification": CORTEX_CLASSIFICATION, "templates": templates,
                "steps": steps, "count": len(steps)}
    except Exception as exc:
        logger.warning("handle_workflow_decision_steps: %s", exc)
        return {"error": str(exc)}


def handle_twin_governance(args: dict) -> dict:
    """MCP: the governance twins' latest observations, a replay, or a thread (icx-cnf-03).

    Pattern A, read-only. Taking a new observation records evidence, so it is
    the console's or the CLI's to do, not an agent's.
    """
    try:
        from tools.twin_core import governance

        thread_id = str(args.get("thread_id") or "").strip()
        if thread_id:
            # icx-sec-01: an agent is in no org; it follows only what an agent may see.
            return {"classification": CORTEX_CLASSIFICATION,
                    "thread": governance.resolve_thread(thread_id,
                                                        reader=governance.agent_reader("twin-governance"))}
        # icx-sec-03: an agent, in no org, sees a recorded finding only when it may follow the finding's thread.
        agent = governance.agent_reader("twin-governance")
        obs_id = str(args.get("observation_id") or "").strip()
        if obs_id:
            result = governance.replay_any(obs_id)
            if result.get("envelope") is not None:
                result["envelope"] = governance.held_envelope(result["envelope"], agent)
            return {"classification": CORTEX_CLASSIFICATION, "replay": result}
        canvas = str(args.get("canvas") or "").strip()
        twins = governance.latest_envelopes(reader=agent)
        if canvas:
            twins = [t for t in twins if t["canvas"] == canvas]
            if not twins:
                return {"error": f"no governance twin {canvas!r}"}
        return {"classification": CORTEX_CLASSIFICATION, "twins": twins}
    except Exception as exc:
        logger.warning("handle_twin_governance: %s", exc)
        return {"error": str(exc)}


def handle_coe_standards(args: dict) -> dict:
    """MCP (icx-coe-01): the engineering standards register, or one standard with its history.

    Read-only: every standard's state, the version in force and who put it there
    (a person's signed step or the labelled bootstrap seed), and whether its
    check-as-code resolves. Proposes, reviews, adopts and deprecates nothing.
    """
    try:
        from tools.idp import standards

        sid = str(args.get("standard_id") or "").strip()
        if sid:
            try:
                return {"classification": CORTEX_CLASSIFICATION,
                        "standard": standards.standard_view(sid)}
            except standards.StandardRefused as exc:
                return exc.to_dict()
        return {"classification": CORTEX_CLASSIFICATION, "register": standards.register_view()}
    except Exception as exc:
        logger.warning("handle_coe_standards: %s", exc)
        return {"error": str(exc)}


def handle_coe_standard_propose(args: dict) -> dict:
    """MCP (icx-coe-01): an agent proposes an engineering standard as a DRAFT.

    Recorded as ``agent:<agent_id>`` (actor kind agent). A draft decides nothing:
    review, adoption and deprecation are a person's declared steps on
    /idp/standards, and declared.take_step refuses anyone who is not a person.
    """
    try:
        from tools.idp import standards

        agent = str(args.get("agent_id") or "mcp").strip() or "mcp"
        data = dict(args)
        if isinstance(data.get("sources"), list):
            data["sources"] = "\n".join(str(s) for s in data["sources"])
        try:
            out = standards.propose(standards.entry_from_form(data),
                                    {"id": f"agent:{agent}", "role": "service"},
                                    note=str(args.get("note") or ""))
        except standards.StandardRefused as exc:
            return exc.to_dict()
        return {"classification": CORTEX_CLASSIFICATION, "draft": out,
                "next": "a steward who is not the author reviews it on /idp/standards"}
    except Exception as exc:
        logger.warning("handle_coe_standard_propose: %s", exc)
        return {"error": str(exc)}


def handle_coe_exemptions(args: dict) -> dict:
    """MCP (icx-coe-02): scorecard exemptions that expire, or one with its history.

    Read-only: every exemption's scope, the standards it waives, its expiry
    state (active, expiring, expired, pending, renewal pending, denied, revoked)
    and the gate (an expired exemption fails the scorecard). ``as_of`` looks
    ahead. Grants, renews and revokes nothing.
    """
    try:
        from tools.idp import exemptions

        ref = str(args.get("ref") or "").strip()
        if ref:
            try:
                return {"classification": CORTEX_CLASSIFICATION,
                        "exemption": exemptions.exemption_view(ref)}
            except exemptions.ExemptionError as exc:
                return exc.to_dict()
        return {"classification": CORTEX_CLASSIFICATION,
                "exemptions": exemptions.exemptions_view(as_of=str(args.get("as_of") or ""))}
    except Exception as exc:
        logger.warning("handle_coe_exemptions: %s", exc)
        return {"error": str(exc)}


def handle_coe_exemption_request(args: dict) -> dict:
    """MCP (icx-coe-02): an agent drafts an exemption REQUEST, recorded as ``agent:<id>``.

    A request decides nothing: it waives no rule until a person who did not
    request it grants it on /idp/exemptions (decl-wft-coe-exemption-grant), and
    it needs an expiry like any other.
    """
    try:
        from tools.idp import exemptions

        agent = str(args.get("agent_id") or "mcp").strip() or "mcp"
        try:
            out = exemptions.request_exemption(
                str(args.get("scorecard") or "component-readiness"), str(args.get("rule") or ""),
                str(args.get("component") or ""), reason=str(args.get("reason") or ""),
                requested_by=f"agent:{agent}", expires=str(args.get("expires") or ""),
                scope=str(args.get("scope") or "rule"), scope_ref=str(args.get("scope_ref") or ""),
                standards=list(args.get("standards") or []), actor_kind="agent")
        except exemptions.ExemptionError as exc:
            return exc.to_dict()
        return {"classification": CORTEX_CLASSIFICATION, "draft": out,
                "next": "a person who did not request it grants or denies it on /idp/exemptions"}
    except Exception as exc:
        logger.warning("handle_coe_exemption_request: %s", exc)
        return {"error": str(exc)}


def handle_coe_adrs(args: dict) -> dict:
    """MCP (icx-coe-02): the architecture decision records, or one ADR with its history.

    Read-only: every ADR's status (records merged with the ledger), what it
    supersedes, its links to platform-model requirements and engineering
    standards, and whether the flat doc matches the records. Proposes, accepts
    and supersedes nothing.
    """
    try:
        from tools.idp import adrs

        aid = str(args.get("adr_id") or "").strip()
        if aid:
            try:
                return {"classification": CORTEX_CLASSIFICATION, "adr": adrs.adr_view(aid)}
            except adrs.AdrRefused as exc:
                return exc.to_dict()
        view = adrs.adrs_view(query=str(args.get("q") or ""))
        limit = max(1, min(int(args.get("limit") or 50), 500))
        view["adrs"] = view["adrs"][:limit]
        return {"classification": CORTEX_CLASSIFICATION, "register": view}
    except Exception as exc:
        logger.warning("handle_coe_adrs: %s", exc)
        return {"error": str(exc)}


def handle_coe_adr_propose(args: dict) -> dict:
    """MCP (icx-coe-02): an agent proposes an ADR as a DRAFT, recorded as ``agent:<id>``.

    A draft decides nothing: a person who is not its author accepts or returns
    it, and later supersedes it, each a declared step on /idp/adrs.
    """
    try:
        from tools.idp import adrs

        agent = str(args.get("agent_id") or "mcp").strip() or "mcp"
        try:
            out = adrs.propose(adrs.entry_from_form(dict(args)),
                               {"id": f"agent:{agent}", "role": "service"},
                               note=str(args.get("note") or ""))
        except adrs.AdrRefused as exc:
            return exc.to_dict()
        return {"classification": CORTEX_CLASSIFICATION, "draft": out,
                "next": "a person who is not the author accepts or returns it on /idp/adrs"}
    except Exception as exc:
        logger.warning("handle_coe_adr_propose: %s", exc)
        return {"error": str(exc)}


def handle_coe_conformance(args: dict) -> dict:
    """MCP (icx-coe-03): the CoE scorecards per repo, one repo graded now, or its newest published bundle.

    Read-only: every standard's status against the repo (a scorecard rule by machine,
    a manual step needs evidence, never passed), the exemptions with expiry, the
    delivery evidence (unverified when there is no data) and the linked ADRs.
    Prepares and publishes nothing.
    """
    try:
        from tools.idp import conformance

        repo = str(args.get("repo") or "").strip()
        if not repo:
            return {"classification": CORTEX_CLASSIFICATION, "repos": conformance.repos_view()}
        try:
            if args.get("published"):
                b = conformance.published_bundle(repo)
                if b is None:
                    return {"error": f"no bundle of {repo} has been published", "code": "unpublished"}
                return {"classification": CORTEX_CLASSIFICATION, "bundle": b}
            return {"classification": CORTEX_CLASSIFICATION,
                    "repo": conformance.repo_view(repo, as_of=str(args.get("as_of") or "") or None)}
        except conformance.ConformanceRefused as exc:
            return exc.to_dict()
    except Exception as exc:
        logger.warning("handle_coe_conformance: %s", exc)
        return {"error": str(exc)}


def handle_coe_conformance_prepare(args: dict) -> dict:
    """MCP (icx-coe-03): an agent prepares a repo's conformance bundle as a DRAFT, recorded as ``agent:<id>``.

    Preparing decides nothing and nothing leaves: a person who did not prepare it
    publishes it to ICDEV[OS] or refuses it on /idp/conformance
    (decl-wft-coe-conformance-publish).
    """
    try:
        from tools.idp import conformance

        agent = str(args.get("agent_id") or "mcp").strip() or "mcp"
        try:
            out = conformance.prepare(str(args.get("repo") or ""), {"id": f"agent:{agent}", "role": "service"},
                                      as_of=str(args.get("as_of") or "") or None, note=str(args.get("note") or ""))
        except conformance.ConformanceRefused as exc:
            return exc.to_dict()
        return {"classification": CORTEX_CLASSIFICATION, "draft": out,
                "next": "a person who did not prepare it publishes it or refuses it on /idp/conformance"}
    except Exception as exc:
        logger.warning("handle_coe_conformance_prepare: %s", exc)
        return {"error": str(exc)}


def handle_coe_golden_paths(args: dict) -> dict:
    """MCP (icx-coe-04): the golden paths, or one path, against the standards in force.

    Read-only: each path's version in use, the standards it declares by id and version, whether it
    is behind the standards in force, and its last drift check. With ``check``: every declared path
    against the register (``--check``). Proposes, drift-checks and publishes nothing.
    """
    try:
        from tools.idp import golden_paths

        path_id = str(args.get("path_id") or "").strip()
        try:
            if args.get("check"):
                return {"classification": CORTEX_CLASSIFICATION,
                        "check": golden_paths.check(str(args.get("source") or "register"))}
            if path_id:
                return {"classification": CORTEX_CLASSIFICATION, "path": golden_paths.path_view(path_id)}
            return {"classification": CORTEX_CLASSIFICATION, "paths": golden_paths.paths_view()}
        except golden_paths.GoldenPathRefused as exc:
            return exc.to_dict()
    except Exception as exc:
        logger.warning("handle_coe_golden_paths: %s", exc)
        return {"error": str(exc)}


def handle_coe_golden_path_propose(args: dict) -> dict:
    """MCP (icx-coe-04): an agent proposes a golden path version as a DRAFT, recorded as ``agent:<id>``.

    Proposing decides nothing: its drift check is run on /idp/golden-paths (or by CI), and a person
    who did not author it publishes it or refuses (decl-wft-coe-golden-path-publish).
    """
    try:
        from tools.idp import golden_paths

        agent = str(args.get("agent_id") or "mcp").strip() or "mcp"
        try:
            try:
                view = golden_paths.path_view(str(args.get("path_id") or ""))
                base = view["versions"][-1]["entry"] if view["versions"] else view["declared"]
            except golden_paths.GoldenPathRefused:
                base = None
            out = golden_paths.propose(
                golden_paths.entry_from_form({"id": args.get("path_id"), "version": args.get("version"),
                                              "satisfies": args.get("satisfies")}, base),
                {"id": f"agent:{agent}", "role": "service"}, note=str(args.get("note") or ""))
        except golden_paths.GoldenPathRefused as exc:
            return exc.to_dict()
        return {"classification": CORTEX_CLASSIFICATION, "draft": out,
                "next": "its drift check runs; a person who did not author it publishes it on /idp/golden-paths"}
    except Exception as exc:
        logger.warning("handle_coe_golden_path_propose: %s", exc)
        return {"error": str(exc)}


def handle_cop_academy(args: dict) -> dict:
    """MCP (icx-cop-01): the FORGE Academy CoP tracks, the xAPI statements and the batch ledger.

    Read-only: the tracks with their questions and never an answer, the statements
    the ledger supports now, and the newest prepared and published batch (or, with
    published=true, the published batch, its publication and its verification).
    Attempts, prepares and publishes nothing.
    """
    try:
        from tools.idp import cop_tracks

        try:
            if args.get("published"):
                pub = cop_tracks.published()
                if pub is None:
                    return {"error": "no xAPI batch has been published", "code": "unpublished"}
                return {"classification": CORTEX_CLASSIFICATION, **pub, "verify": cop_tracks.verify_published()}
            v = cop_tracks.view(None)
            return {"classification": CORTEX_CLASSIFICATION, "tracks": v["tracks"], "statements": v["statements"],
                    "ledger": {k: v["ledger"].get(k) for k in ("prepared", "published", "chain", "next", "template")},
                    "schema": v["schema"], "config": v["config"]}
        except cop_tracks.CopRefused as exc:
            return exc.to_dict()
    except Exception as exc:
        logger.warning("handle_cop_academy: %s", exc)
        return {"error": str(exc)}


def handle_cop_academy_xapi_prepare(args: dict) -> dict:
    """MCP (icx-cop-01): an agent prepares the Academy's xAPI batch as a DRAFT, recorded as ``agent:<id>``.

    Preparing decides nothing and nothing leaves: a person who did not prepare it
    publishes it to ICDEV[OS] or refuses it on /idp/cop-tracks
    (decl-wft-cop-academy-xapi-publish).
    """
    try:
        from tools.idp import cop_tracks

        agent = str(args.get("agent_id") or "mcp").strip() or "mcp"
        try:
            out = cop_tracks.prepare({"id": f"agent:{agent}", "role": "service"}, note=str(args.get("note") or ""))
        except cop_tracks.CopRefused as exc:
            return exc.to_dict()
        return {"classification": CORTEX_CLASSIFICATION, "draft": out,
                "next": "a person who did not prepare it publishes it or refuses it on /idp/cop-tracks"}
    except Exception as exc:
        logger.warning("handle_cop_academy_xapi_prepare: %s", exc)
        return {"error": str(exc)}


def handle_data_discovery_export(args: dict) -> dict:
    """MCP (osx-cap-02): the data discovery export -- every declared source, one source's bundle built now, or its
    newest published bundle.

    Read-only: metadata only (types, counts, PII flags by pattern name, rule-based anomalies, quality results,
    catalogue entries), never a datum. Prepares and publishes nothing.
    """
    try:
        from tools.data_canvas import discovery_bundle

        source = str(args.get("source") or "").strip()
        if not source:
            return {"classification": CORTEX_CLASSIFICATION, "sources": discovery_bundle.sources_view()}
        try:
            if args.get("published"):
                b = discovery_bundle.published_bundle(source)
                if b is None:
                    return {"error": f"no bundle of {source} has been published", "code": "unpublished"}
                return {"classification": CORTEX_CLASSIFICATION, "bundle": b}
            return {"classification": CORTEX_CLASSIFICATION,
                    "source": discovery_bundle.source_view(source, profile_id=str(args.get("profile") or "") or None)}
        except discovery_bundle.DiscoveryRefused as exc:
            return exc.to_dict()
    except Exception as exc:
        logger.warning("handle_data_discovery_export: %s", exc)
        return {"error": str(exc)}


def handle_data_discovery_prepare(args: dict) -> dict:
    """MCP (osx-cap-02): an agent prepares a source's discovery bundle as a DRAFT, recorded as ``agent:<id>``.

    Preparing decides nothing and nothing leaves: a person who did not prepare it publishes it to ICDEV[OS] or
    refuses it on /data-discovery/ (decl-wft-data-discovery-publish).
    """
    try:
        from tools.data_canvas import discovery_bundle

        agent = str(args.get("agent_id") or "mcp").strip() or "mcp"
        try:
            out = discovery_bundle.prepare(str(args.get("source") or ""), {"id": f"agent:{agent}", "role": "service"},
                                           profile_id=str(args.get("profile") or "") or None,
                                           as_of=str(args.get("as_of") or "") or None, note=str(args.get("note") or ""))
        except discovery_bundle.DiscoveryRefused as exc:
            return exc.to_dict()
        return {"classification": CORTEX_CLASSIFICATION, "draft": out,
                "next": "a person who did not prepare it publishes it or refuses it on /data-discovery/"}
    except Exception as exc:
        logger.warning("handle_data_discovery_prepare: %s", exc)
        return {"error": str(exc)}


def handle_aibom_export(args: dict) -> dict:
    """MCP (osx-cop-02): ICDEV[IT]'s AI-BOM export -- the declared AI components, the AI-BOM built now, the ledger, or
    the newest published bundle.

    Read-only: prompts by digest, never their text. Prepares and publishes nothing.
    """
    try:
        from tools.compliance import aibom_bundle

        try:
            if args.get("published"):
                b = aibom_bundle.published_bundle()
                if b is None:
                    return {"error": "no AI-BOM has been published", "code": "unpublished"}
                return {"classification": CORTEX_CLASSIFICATION, "bundle": b}
            return {"classification": CORTEX_CLASSIFICATION,
                    "aibom": aibom_bundle.view(as_of=str(args.get("as_of") or "") or None)}
        except aibom_bundle.AIBOMRefused as exc:
            return exc.to_dict()
    except Exception as exc:
        logger.warning("handle_aibom_export: %s", exc)
        return {"error": str(exc)}


def handle_aibom_prepare(args: dict) -> dict:
    """MCP (osx-cop-02): an agent prepares ICDEV[IT]'s AI-BOM as a DRAFT, recorded as ``agent:<id>``.

    Preparing decides nothing and nothing leaves: a person who did not prepare it publishes it to ICDEV[OS] or refuses
    it on /ai-bom/ (decl-wft-aibom-publish).
    """
    try:
        from tools.compliance import aibom_bundle

        agent = str(args.get("agent_id") or "mcp").strip() or "mcp"
        try:
            out = aibom_bundle.prepare({"id": f"agent:{agent}", "role": "service"},
                                       as_of=str(args.get("as_of") or "") or None, note=str(args.get("note") or ""))
        except aibom_bundle.AIBOMRefused as exc:
            return exc.to_dict()
        return {"classification": CORTEX_CLASSIFICATION, "draft": out,
                "next": "a person who did not prepare it publishes it or refuses it on /ai-bom/"}
    except Exception as exc:
        logger.warning("handle_aibom_prepare: %s", exc)
        return {"error": str(exc)}


def handle_finops_focus(args: dict) -> dict:
    """MCP (osx-cop-05): the FOCUS cost bundles FinOps hands ICDEV[OS]'s Cloud CoP (/idp/finops/focus).

    Read-only: with nothing, every billing month's ledger state, the exports and the schema pin;
    with ``export``, the DRAFT bundle that export would be prepared as (each declared workload's
    total, the unattributed rows); with ``event`` (or ``latest``), a published bundle as
    ICDEV[OS] imports it. Prepares and publishes nothing.
    """
    try:
        from tools.finops import focus_bundle

        try:
            event = str(args.get("event") or "").strip()
            export = str(args.get("export") or "").strip()
            if event:
                b = focus_bundle.published_bundle(event)
                if b is None:
                    return {"error": f"no published FOCUS bundle {event!r}", "code": "unpublished"}
                return {"classification": CORTEX_CLASSIFICATION, "bundle": b}
            if export:
                return {"classification": CORTEX_CLASSIFICATION, "draft": focus_bundle.preview(export)}
            return {"classification": CORTEX_CLASSIFICATION, "ledger": focus_bundle.ledger_view()}
        except focus_bundle.FocusRefused as exc:
            return exc.to_dict()
    except Exception as exc:
        logger.warning("handle_finops_focus: %s", exc)
        return {"error": str(exc)}


def handle_finops_focus_prepare(args: dict) -> dict:
    """MCP (osx-cop-05): an agent prepares a FOCUS cost bundle as a DRAFT, recorded as ``agent:<id>``.

    Preparing decides nothing and nothing leaves: a person who did not prepare it
    publishes it to ICDEV[OS] or refuses it on /idp/finops/focus
    (decl-wft-finops-focus-publish).
    """
    try:
        from tools.finops import focus_bundle

        agent = str(args.get("agent_id") or "mcp").strip() or "mcp"
        try:
            out = focus_bundle.prepare(str(args.get("export") or ""), {"id": f"agent:{agent}", "role": "service"},
                                       note=str(args.get("note") or ""))
        except focus_bundle.FocusRefused as exc:
            return exc.to_dict()
        return {"classification": CORTEX_CLASSIFICATION, "draft": out,
                "next": "a person who did not prepare it publishes it or refuses it on /idp/finops/focus"}
    except Exception as exc:
        logger.warning("handle_finops_focus_prepare: %s", exc)
        return {"error": str(exc)}


def _as_unknown_target(tid: str, call) -> dict:
    """The answer ``call`` gives for a target id that does not exist, with the caller's id in it: what an agent gets
    for a target it may not see (icx-sec-02), so the answer cannot tell the two apart."""
    import json as _json
    import secrets

    from tools.vulnresearch import ledger

    fake = f"vrt-{secrets.token_hex(5)}"
    try:
        out = call(fake)
    except ledger.LedgerRefused as exc:
        out = exc.to_dict()
    return _json.loads(_json.dumps(out).replace(fake, _json.dumps(str(tid))[1:-1]))


def handle_vulnresearch_status(args: dict) -> dict:
    """MCP (icx-ent-01): read vulnerability discovery. Sealed PoVs are never returned. Changes nothing."""
    try:
        from tools.vulnresearch import benchmark, bundle, discovery, patches, targets

        # icx-sec-02: an agent is in no org, so it sees the synthetic benchmark only; any other target answers
        # exactly as one that does not exist (it is looked up as one).
        from tools.twin_core.governance import agent_reader

        agent = agent_reader("vulnresearch")
        tid = str(args.get("target_id") or "").strip()
        if not tid:
            return {"classification": CORTEX_CLASSIFICATION, "targets": targets.targets_view(reader=agent),
                    "measurement": benchmark.latest()}
        if not targets.visible_id(tid, agent):
            return _as_unknown_target(tid, lambda t: targets.state(t))
        try:
            return {"classification": CORTEX_CLASSIFICATION, "target": targets.state(tid),
                    "runs": discovery.runs(tid)[:3], "patches": patches.patches_for(tid),
                    "bundle": bundle.ledger_view(tid)}
        except targets.TargetRefused as exc:
            return exc.to_dict()
    except Exception as exc:
        logger.warning("handle_vulnresearch_status: %s", exc)
        return {"error": str(exc)}


def handle_vulnresearch_prepare(args: dict) -> dict:
    """MCP (icx-ent-01): an agent prepares a target's findings bundle as a DRAFT, recorded as ``agent:<id>``.

    Preparing decides nothing and nothing leaves: a person who did not prepare it publishes it to ICDEV[OS] or
    refuses it on /vulnresearch/ (decl-wft-vr-findings-publish).
    """
    try:
        from tools.vulnresearch import bundle

        agent = str(args.get("agent_id") or "mcp").strip() or "mcp"
        tid = str(args.get("target_id") or "")
        actor = {"id": f"agent:{agent}", "role": "service"}
        from tools.twin_core.governance import agent_reader
        from tools.vulnresearch import targets

        if not targets.visible_id(tid, agent_reader("vulnresearch")):   # icx-sec-02: as for an unknown target
            return _as_unknown_target(tid, lambda t: bundle.prepare(t, actor, note=str(args.get("note") or "")))
        try:
            out = bundle.prepare(tid, actor, note=str(args.get("note") or ""))
        except bundle.BundleRefused as exc:
            return exc.to_dict()
        return {"classification": CORTEX_CLASSIFICATION, "draft": out,
                "next": "a person who did not prepare it publishes it or refuses it on /vulnresearch/"}
    except Exception as exc:
        logger.warning("handle_vulnresearch_prepare: %s", exc)
        return {"error": str(exc)}


def handle_evidence_collectors_status(args: dict) -> dict:
    """MCP (icx-ent-02): the evidence collectors' systems, one system's newest report, or its published report.

    Read-only, at the MCP results' marking, and SYNTHETIC systems only: an agent is in no org and
    names itself, so no customer's system is ever shown; the rest are counted, never described,
    and a system id that is not visible reads exactly as one that does not exist. Credentials are
    references and never returned. Prepares and publishes nothing.
    """
    try:
        from tools.evidence_collectors import service

        reader = service.mcp_reader(str(args.get("agent_id") or "mcp").strip() or "mcp")
        sid = str(args.get("system") or "").strip()
        try:
            if not sid:
                return {"classification": CORTEX_CLASSIFICATION, "systems": service.systems_view(reader)}
            if args.get("published"):
                b = service.published_bundle(sid, reader)
                if b is None:
                    return {"error": "no report of this system has been published", "code": "unpublished"}
                return {"classification": CORTEX_CLASSIFICATION, "bundle": b}
            return {"classification": CORTEX_CLASSIFICATION, "system": service.system_view(sid, reader)}
        except service.Refused as exc:
            return exc.to_dict()
    except Exception as exc:
        logger.warning("handle_evidence_collectors_status: %s", type(exc).__name__)
        return {"error": f"the evidence collectors could not be read ({type(exc).__name__})"}


def handle_evidence_collectors_prepare(args: dict) -> dict:
    """MCP (icx-ent-02): an agent collects (read-only) and prepares a SYNTHETIC system's report as a DRAFT, as
    ``agent:<id>``; never a customer's system, and at most once per system per the configured interval.

    Preparing decides nothing and nothing leaves: a person of the system's org who did not
    prepare it publishes it to ICDEV[OS] or refuses it on /evidence-collectors/
    (decl-wft-ec-evidence-publish).
    """
    try:
        from tools.evidence_collectors import service

        agent = str(args.get("agent_id") or "mcp").strip() or "mcp"
        try:
            out = service.prepare(str(args.get("system") or ""), {"id": f"agent:{agent}", "role": "service"},
                                  service.mcp_reader(agent), note=str(args.get("note") or ""))
        except service.Refused as exc:
            return exc.to_dict()
        return {"classification": CORTEX_CLASSIFICATION, "draft": out,
                "next": "a person of the system's org who did not prepare it publishes it or refuses it on "
                        "/evidence-collectors/"}
    except Exception as exc:
        logger.warning("handle_evidence_collectors_prepare: %s", type(exc).__name__)
        return {"error": f"the report could not be prepared ({type(exc).__name__})"}


def handle_factory_builds_status(args: dict) -> dict:
    """MCP (icx-ent-03): the signed factory builds' targets, one target's newest build, or its published build.

    Read-only, at the MCP results' marking, and SYNTHETIC targets only: an agent is in no org, so no
    customer's target is ever shown; the rest are counted, never described, and a target id that is
    not visible reads exactly as one that does not exist. It never builds, signs or publishes.
    """
    try:
        from tools.factory_builds import service

        reader = service.mcp_reader(str(args.get("agent_id") or "mcp").strip() or "mcp")
        tid = str(args.get("target") or "").strip()
        try:
            if not tid:
                return {"classification": CORTEX_CLASSIFICATION, "targets": service.targets_view(reader)}
            if args.get("export"):
                return {"classification": CORTEX_CLASSIFICATION, "export": service.export(tid, reader)}
            return {"classification": CORTEX_CLASSIFICATION, "target": service.target_view(tid, reader)}
        except service.Refused as exc:
            return exc.to_dict()
    except Exception as exc:
        logger.warning("handle_factory_builds_status: %s", type(exc).__name__)
        return {"error": f"the factory builds could not be read ({type(exc).__name__})"}


def handle_store_publisher_status(args: dict) -> dict:
    """MCP (icx-ent-04): the store publisher's packages, one package's newest version, or its published version.

    Read-only, at the MCP results' marking, and SYNTHETIC packages only: an agent is in no org, so no
    customer's package is ever shown; the rest are counted, never described, and a package id that is
    not visible reads exactly as one that does not exist. It never prepares, signs or publishes.
    """
    try:
        from tools.store_publisher import service

        reader = service.mcp_reader(str(args.get("agent_id") or "mcp").strip() or "mcp")
        pid = str(args.get("package") or "").strip()
        try:
            if not pid:
                return {"classification": CORTEX_CLASSIFICATION, "packages": service.packages_view(reader)}
            return {"classification": CORTEX_CLASSIFICATION, "package": service.package_view(pid, reader)}
        except service.Refused as exc:
            return exc.to_dict()
    except Exception as exc:
        logger.warning("handle_store_publisher_status: %s", type(exc).__name__)
        return {"error": f"the store publisher could not be read ({type(exc).__name__})"}
