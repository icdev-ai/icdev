# CUI // SP-CTI
"""tools/builder/code_generator.py is retired, and the MCP tool that fronted it is gone.

The module was lost in 40a260846 (2026-04-02): its body was replaced by imports from
four sub-modules that were never committed, so it could not import from then on. The
owner retired it (round 19). The builder MCP tool ``generate_code`` resolved through it,
and no revision of the module ever defined ``generate_code`` -- the tool never worked,
and a tool that only returns an error is noise for an agent choosing tools, so it is
deregistered (round 20). The MBSE server's own ``generate_code`` (registered as
``mbse_generate_code``) is a different tool and stays.
"""
from __future__ import annotations

import importlib
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def test_the_module_and_its_twin_are_gone():
    assert not (ROOT / "tools/builder/code_generator.py").exists()
    assert not (ROOT / "icdev/tools/builder/code_generator.py").exists()


def test_the_builder_mcp_tool_is_deregistered():
    from tools.mcp import tool_registry

    assert "generate_code" not in tool_registry.TOOL_REGISTRY
    assert "mbse_generate_code" in tool_registry.TOOL_REGISTRY  # the MBSE tool is a different one
    builder = importlib.import_module("tools.mcp.builder_server")
    assert not hasattr(builder, "handle_generate_code")
    assert "generate_code" not in (ROOT / "tools/mcp/builder_server.py").read_text(encoding="utf-8")


def test_no_skill_tells_an_agent_to_use_it():
    for rel in (".claude/skills/icdev-build/SKILL.md", ".agents/skills/icdev-build/SKILL.md"):
        assert "Use the `generate_code` MCP tool" not in (ROOT / rel).read_text(encoding="utf-8"), rel
    import json
    skills = json.loads((ROOT / "tools/skills/registry.json").read_text(encoding="utf-8"))["skills"]
    assert not [r for s in skills.values() for r in s.get("mcp_references", []) if "`generate_code`" in r]


def test_the_full_sdlc_generate_step_builds_through_anvil():
    tpl = yaml.safe_load((ROOT / "args/workflow_templates/full_sdlc.yaml").read_text(encoding="utf-8"))
    step = next(s for s in tpl["steps"] if s["id"] == "generate")
    assert step["tool"] == "tools/anvil/build.py"
    assert step["inject_project_id"] is False and step["inject_run_id"] is False
    assert (ROOT / step["tool"]).is_file()


#: Agent-facing text that named the builder tool (review round 19). MBSE's own
#: generate_code (model -> implementation) is a different tool and is not scanned for.
AGENT_FACING = [
    ".github/prompts/icdev-build.prompt.md",
    "goals/agentic_generation.md",
    "goals/agentic_threat_model.md",
    "goals/owasp_agentic_security.md",
    ".claude/skills/icdev-build/SKILL.md",
    ".agents/skills/icdev-build/SKILL.md",
]


def test_no_prompt_goal_or_skill_points_an_agent_at_it():
    offenders = []
    for rel in AGENT_FACING:
        for twin in (rel, "icdev/data/" + rel):
            path = ROOT / twin
            if not path.exists():
                continue
            for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if "generate_code" in line and "retired" not in line and "40a260846" not in line:
                    offenders.append(f"{twin}:{n}: {line.strip()[:100]}")
    assert not offenders, offenders
