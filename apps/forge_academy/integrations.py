# CUI // SP-CTI
"""FORGE Academy integrations — bridge to AISG, RAG, and ICDEV systems."""

import json
import logging
import uuid

from .db import save_workflow_submission

_log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# AISG skill gap tracker
# ---------------------------------------------------------------------------

def record_skill_usage(email: str, skill_tag: str) -> None:
    """Feed mission step completions into AISG skill gap tracker."""
    if not email or not skill_tag:
        return
    try:
        from tools.aisg.skill_gap_tracker import record_usage
        record_usage(email, skill_tag)
    except Exception as e:
        _log.warning("skill_gap_tracker.record_usage failed: %s", e)


# ---------------------------------------------------------------------------
# AISG learning track integration
# ---------------------------------------------------------------------------

def advance_learning_track(email: str, track_id: str = "practitioner") -> None:
    """Advance AISG learning track milestone when a FORGE mission completes."""
    if not email:
        return
    try:
        from tools.aisg.learning_paths import record_task_complete, activate_track
        activate_track(email, track_id)
        record_task_complete(email, track_id)
    except Exception as e:
        _log.warning("learning_paths advance failed: %s", e)


# ---------------------------------------------------------------------------
# AISG pattern deployment (for guided missions)
# ---------------------------------------------------------------------------

def deploy_pattern(pattern_id: str, target_dir: str = None) -> dict:
    """Deploy an AISG pattern from a guided mission."""
    try:
        from tools.aisg.pattern_registry import deploy_pattern as _deploy
        return _deploy(pattern_id, target_dir or ".")
    except Exception as e:
        _log.warning("pattern_registry.deploy_pattern failed: %s", e)
        return {"status": "error", "message": str(e)}


def patterns_status() -> dict:
    """Patterns plus WHY the list is empty when it is.

    This used to be a bare try/except returning [] at warning level, which made
    a broken pattern source indistinguishable from "no patterns configured" —
    the Workflow Builder rendered "No patterns available." either way, and
    nothing reached a health check (fga-fix-05). In the default environment the
    real cause is `no such table: aisg_patterns`: the module imports fine, the
    AISG table simply has not been created, so this was never an import failure.

    Returns ``{"patterns": list, "available": bool, "error": str | None}``.
    ``available`` False means the source could not be consulted; an empty list
    with ``available`` True means there genuinely are none.
    """
    try:
        from tools.aisg.pattern_registry import list_patterns as _list
        return {"patterns": _list() or [], "available": True, "error": None}
    except Exception as e:
        _log.error(
            "FORGE Academy: pattern registry unavailable — the Workflow Builder "
            "palette will be empty: %s", e, exc_info=True,
        )
        return {"patterns": [], "available": False, "error": str(e)}


def list_patterns() -> list:
    """Back-compat wrapper. Prefer :func:`patterns_status` for new callers."""
    return patterns_status()["patterns"]


# ---------------------------------------------------------------------------
# Role detection via AISG WizardEngine
# ---------------------------------------------------------------------------

def detect_role_from_answers(answers: dict) -> dict:
    """Run WizardEngine to detect recommended role + goals from profile answers."""
    try:
        import secrets
        from tools.aisg.wizard import WizardEngine
        token = secrets.token_hex(8)
        engine = WizardEngine()
        return engine.process(token, answers)
    except Exception as e:
        _log.warning("WizardEngine.process failed: %s", e)
        return {"recommended_goals": [], "recommended_skills": [], "sprint_plan_tasks": []}


# ---------------------------------------------------------------------------
# Workflow builder
# ---------------------------------------------------------------------------

def create_workflow(name: str, canvas_json: dict, user_id: int, save: bool = True) -> dict:
    """Render the goal for a drawn workflow and, unless previewing, store both.

    ``status`` is "ok" only when the goal was rendered and, if ``save``, the row
    was committed. ``invalid`` True marks a bad request as opposed to a failed save.
    """
    from .workflow_builder import generate_goal_md, validate_canvas

    try:
        canvas = validate_canvas(canvas_json)
        goal_md = generate_goal_md(canvas, name)
    except ValueError as e:
        return {"status": "error", "invalid": True, "message": str(e)}
    if not save:
        return {"status": "ok", "design_id": None, "goal_md": goal_md}
    design_id = uuid.uuid4().hex[:12]
    try:
        save_workflow_submission(user_id, design_id, name, goal_md, json.dumps(canvas))
    except Exception as e:
        _log.error("workflow submission was not saved: %s", e, exc_info=True)
        return {"status": "error", "message": "The workflow could not be saved."}
    return {"status": "ok", "design_id": design_id, "goal_md": goal_md}


# ---------------------------------------------------------------------------
# ICDEV Studio canvas launcher (for studio-type missions)
# ---------------------------------------------------------------------------

CANVAS_ROUTES = {
    "ndc": "/network-design",
    "sdc": "/security-canvas",
    "pdc": "/pipeline",
    "bdc": "/business-canvas",
    "ddc": "/data-canvas",
    "odc": "/observability",
    "idc": "/intake",
}

def get_studio_url(canvas: str, scenario_id: str = None) -> str:
    base = CANVAS_ROUTES.get(canvas.lower(), "/forge-studio")
    if scenario_id:
        return f"{base}?scenario={scenario_id}"
    return base


# ---------------------------------------------------------------------------
# Multi-stream chat launcher (for chat-lab missions)
# ---------------------------------------------------------------------------

def get_chat_lab_url(scenario_id: str, role: str = None) -> str:
    """Generate a /simulate/chat URL pre-configured for a training scenario."""
    params = f"scenario={scenario_id}"
    if role:
        params += f"&role={role}"
    return f"/simulate/chat?{params}"
