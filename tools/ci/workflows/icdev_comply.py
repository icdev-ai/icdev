# [TEMPLATE: CUI // SP-CTI]
# ICDEV™ Comply — Compliance artifact generation workflow
# Runs SSP, POAM, STIG, SBOM, CUI marker and evaluates compliance gate

"""
ICDEV™ Comply — Generate ATO compliance artifacts.

Usage:
    python tools/ci/workflows/icdev_comply.py <issue-number> <run-id>

Workflow:
    1. Load state from previous phase
    2. Generate SSP (System Security Plan)
    3. Generate POAM (Plan of Action and Milestones)
    4. Run STIG checklist
    5. Generate SBOM (Software Bill of Materials)
    6. Apply CUI markings
    7. Evaluate the AI pre-deployment gate (aia-eval-03)
    8. Evaluate compliance gate
    9. Commit artifacts and post results
"""

import logging
import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from tools.ci.modules.state import ICDevState  # noqa: E402
from tools.ci.modules.git_ops import commit_changes  # noqa: E402
from tools.ci.modules.vcs import VCS  # noqa: E402
from tools.ci.modules.workflow_ops import (  # noqa: E402
    BOT_IDENTIFIER,
)
from tools.testing.utils import setup_logger  # noqa: E402

AGENT_COMPLIANCE = "icdev_compliance"


def run_compliance_artifacts(run_id: str, issue_number: str, logger: logging.Logger) -> dict:
    """Generate all compliance artifacts."""
    results = {
        "ssp": {"status": "skipped", "path": ""},
        "poam": {"status": "skipped", "path": ""},
        "stig": {"status": "skipped", "findings": {}},
        "sbom": {"status": "skipped", "path": ""},
        "cui_markings": {"status": "skipped"},
        "ai_predeploy": {"status": "skipped", "blocking": []},
        "gate_passed": False,
        "errors": [],
    }

    project_id = f"issue-{issue_number}"

    # 1. Generate SSP
    logger.info("Generating SSP...")
    try:
        from tools.compliance.ssp_generator import generate_ssp

        ssp_result = generate_ssp(project_id)
        results["ssp"] = {
            "status": "generated",
            "path": ssp_result.get("output_path", ""),
        }
        logger.info(f"SSP generated: {results['ssp']['path']}")
    except ImportError:
        logger.warning("ssp_generator not available, using agent fallback")
        _run_agent_comply(run_id, "ssp", logger)
        results["ssp"]["status"] = "agent_generated"
    except Exception as e:
        logger.error(f"SSP generation failed: {e}")
        results["errors"].append(f"SSP: {e}")

    # 2. Generate POAM
    logger.info("Generating POAM...")
    try:
        from tools.compliance.poam_generator import generate_poam

        poam_result = generate_poam(project_id)
        results["poam"] = {
            "status": "generated",
            "path": poam_result.get("output_path", ""),
        }
        logger.info(f"POAM generated: {results['poam']['path']}")
    except ImportError:
        logger.warning("poam_generator not available, using agent fallback")
        _run_agent_comply(run_id, "poam", logger)
        results["poam"]["status"] = "agent_generated"
    except Exception as e:
        logger.error(f"POAM generation failed: {e}")
        results["errors"].append(f"POAM: {e}")

    # 3. Run STIG checklist
    logger.info("Running STIG checklist...")
    results["stig"] = _run_stig(project_id, logger)
    if results["stig"]["status"] == "unknown":
        results["errors"].append(f"STIG: {results['stig']['error']}")

    # 4. Generate SBOM
    logger.info("Generating SBOM...")
    try:
        from tools.compliance.sbom_generator import generate_sbom

        # generate_sbom takes a project_id (like every sibling step above) and
        # returns the output path as a str. This called it with `project_dir=`
        # and then `.get()` the str, so the step raised TypeError into the
        # handler below on every run and never produced an SBOM.
        sbom_path = generate_sbom(project_id)
        results["sbom"] = {
            "status": "generated",
            "path": str(sbom_path),
        }
        logger.info(f"SBOM generated: {results['sbom']['path']}")
    except ImportError:
        logger.warning("sbom_generator not available, using agent fallback")
        _run_agent_comply(run_id, "sbom", logger)
        results["sbom"]["status"] = "agent_generated"
    except Exception as e:
        logger.error(f"SBOM generation failed: {e}")
        results["errors"].append(f"SBOM: {e}")

    # 5. Apply CUI markings check
    logger.info("Verifying CUI markings...")
    try:
        results["cui_markings"] = _verify_cui_markings(PROJECT_ROOT)
    except Exception as e:
        logger.warning(f"CUI marking check skipped: {e}")
        results["cui_markings"]["status"] = "skipped"

    # 6. AI pre-deployment gate (aia-eval-03): a high-impact AI use case of this
    # project with no current passing eval + red-team evidence, no named owner,
    # ... blocks the pipeline. "Could not run" blocks too -- it is not a pass.
    logger.info("Evaluating AI pre-deployment gate...")
    results["ai_predeploy"] = _run_ai_predeploy_gate(project_id)
    logger.info(f"AI pre-deployment gate: {results['ai_predeploy']['status']}")

    # 7. Evaluate compliance gate
    results["gate_passed"] = _evaluate_compliance_gate(results, logger)

    return results


def _run_stig(project_id: str, logger: logging.Logger) -> dict:
    """STIG checklist result. "unknown" when it could not run -- never a pass.

    Items no auto-check covers come back Not_Reviewed, so ``cat1_count == 0``
    says nothing about them: they are counted and reported.
    """
    try:
        from tools.compliance.stig_checker import run_stig_check

        summary = run_stig_check(project_id)["summary"]
    except Exception as e:  # noqa: BLE001 - a check that cannot run must not read as a pass
        logger.error(f"STIG check failed: {e}")
        return {"status": "unknown", "findings": {}, "error": str(e)}

    cat1_count = summary["CAT1"]["Open"]
    not_reviewed = summary["CAT1"]["Not_Reviewed"]
    if cat1_count:
        logger.warning(f"STIG: {cat1_count} CAT1 findings (blocking)")
    if not_reviewed:
        logger.warning(f"STIG: {not_reviewed} CAT1 items NOT REVIEWED (manual assessment required)")
    return {
        "status": "incomplete" if not_reviewed else "checked",
        "findings": summary,
        "cat1_count": cat1_count,
        "cat1_not_reviewed": not_reviewed,
    }


def _verify_cui_markings(project_dir: Path) -> dict:
    """Count source and document files that carry no CUI banner. Read-only."""
    from tools.compliance.cui_marker import COMMENT_STYLES, DOCUMENT_EXTENSIONS, load_cui_config

    banner = load_cui_config().get("banner_top", "CUI // SP-CTI")
    extensions = set(COMMENT_STYLES) | set(DOCUMENT_EXTENSIONS)
    skip = {"node_modules", "__pycache__", "venv", "env"}
    checked = missing = 0
    for root, dirs, files in os.walk(project_dir):
        dirs[:] = [d for d in dirs if not d.startswith(".") and d not in skip]
        for name in files:
            path = Path(root) / name
            if path.suffix.lower() not in extensions:
                continue
            checked += 1
            if banner not in path.read_text(encoding="utf-8", errors="ignore"):
                missing += 1
    return {"status": "verified", "files_checked": checked, "missing_markings": missing}


def _run_ai_predeploy_gate(project_id: str) -> dict:
    """The AI pre-deployment gate for one project: status + per-use-case blocking lines."""
    try:
        from tools.compliance.ai_predeploy_gate import evaluate_predeploy_gate

        gate = evaluate_predeploy_gate(project_id=project_id)
        return {"status": gate["verdict"], "blocking": gate["blocking"]}
    except Exception as e:  # noqa: BLE001 - a gate that cannot run must not read as a pass
        return {"status": "cannot_run", "blocking": [f"AI pre-deployment gate could not run: {e}"]}


def _run_agent_comply(run_id: str, artifact_type: str, logger: logging.Logger):
    """Fallback: use Claude Code agent to generate compliance artifact."""
    try:
        from tools.ci.modules.agent import execute_template
        from tools.testing.data_types import AgentTemplateRequest

        request = AgentTemplateRequest(
            agent_name=AGENT_COMPLIANCE,
            slash_command="/icdev-comply",
            args=[artifact_type],
            run_id=run_id,
        )
        response = execute_template(request)
        if response.success:
            logger.info(f"Agent generated {artifact_type} artifact")
        else:
            logger.warning(f"Agent {artifact_type} generation produced output but may have issues")
    except Exception as e:
        logger.error(f"Agent fallback for {artifact_type} failed: {e}")


def _evaluate_compliance_gate(results: dict, logger: logging.Logger) -> bool:
    """Evaluate whether compliance gate passes.

    Gate criteria (from security_gates.yaml):
    - 0 CAT1 STIG findings
    - SSP generated or agent-generated
    - SBOM generated or agent-generated
    - AI pre-deployment gate passes or has nothing to gate
    - CUI markings present (warning only)
    """
    gate_passed = True
    reasons = []

    # STIG CAT1 check (blocking)
    stig = results.get("stig", {})
    cat1_count = stig.get("cat1_count", 0)
    if cat1_count > 0:
        gate_passed = False
        reasons.append(f"{cat1_count} CAT1 STIG findings")
    if stig.get("status") == "unknown":
        gate_passed = False
        reasons.append("STIG checklist could not run")

    # SSP check (blocking)
    ssp_status = results.get("ssp", {}).get("status", "skipped")
    if ssp_status in ("skipped",):
        gate_passed = False
        reasons.append("SSP not generated")

    # SBOM check (blocking)
    sbom_status = results.get("sbom", {}).get("status", "skipped")
    if sbom_status in ("skipped",):
        gate_passed = False
        reasons.append("SBOM not generated")

    # AI pre-deployment gate (blocking; aia-eval-03). "skipped" means the step
    # never ran, which is not evidence either.
    ai = results.get("ai_predeploy", {"status": "skipped", "blocking": []})
    if ai.get("status") not in ("pass", "nothing_to_gate"):
        gate_passed = False
        reasons.append(f"AI pre-deployment gate {ai.get('status')}: " + "; ".join(ai.get("blocking") or []))

    # CUI markings (warning only)
    cui = results.get("cui_markings", {})
    missing = cui.get("missing_markings", 0)
    if missing > 0:
        logger.warning(f"CUI markings missing on {missing} files (non-blocking)")

    if gate_passed:
        logger.info("Compliance gate: PASSED")
    else:
        logger.error(f"Compliance gate: FAILED — {'; '.join(reasons)}")

    return gate_passed


def main():
    """Main entry point."""
    if len(sys.argv) < 3:
        print("CUI // SP-CTI")
        print("Usage: python tools/ci/workflows/icdev_comply.py <issue-number> <run-id>")
        print("\nGenerates compliance artifacts: SSP, POAM, STIG, SBOM, CUI markings")
        sys.exit(1)

    issue_number = sys.argv[1]
    run_id = sys.argv[2]

    print("CUI // SP-CTI")
    print(f"ICDEV™ Comply — run_id: {run_id}, issue: #{issue_number}")

    # Set up
    logger = setup_logger(run_id, "icdev_comply")
    state = ICDevState.load(run_id)

    # Run compliance artifacts
    results = run_compliance_artifacts(run_id, issue_number, logger)

    # Commit artifacts
    logger.info("Committing compliance artifacts...")
    commit_msg = f"icdev_compliance: comply: Generate ATO artifacts (run {run_id})"
    success, error = commit_changes(commit_msg)
    if not success:
        logger.warning(f"Commit failed (may be no changes): {error}")

    # Post results to issue
    try:
        platform = state.get("platform", "github")
        vcs = VCS(platform=platform)

        gate_emoji = "PASS" if results["gate_passed"] else "FAIL"
        summary = (
            f"{BOT_IDENTIFIER} **Compliance Phase** — {gate_emoji}\n\n"
            f"| Artifact | Status |\n"
            f"|----------|--------|\n"
            f"| SSP | {results['ssp']['status']} |\n"
            f"| POAM | {results['poam']['status']} |\n"
            f"| STIG | {results['stig']['status']} |\n"
            f"| SBOM | {results['sbom']['status']} |\n"
            f"| CUI Markings | {results['cui_markings']['status']} |\n"
            f"| AI pre-deployment gate | {results['ai_predeploy']['status']} |\n\n"
            f"Run ID: `{run_id}`"
        )

        if results.get("errors"):
            summary += "\n\nErrors:\n" + "\n".join(f"- {e}" for e in results["errors"])

        vcs.comment_on_issue(int(issue_number), summary)
    except Exception as e:
        logger.warning(f"Failed to post compliance results: {e}")

    # Exit code
    if not results["gate_passed"]:
        logger.error("Compliance gate FAILED — pipeline blocked")
        sys.exit(1)

    logger.info("Compliance phase completed successfully")


if __name__ == "__main__":
    main()
