# CUI // SP-CTI
"""The ABAC compliance-officer read rule covers compliance resources only (R13).

``args/security_config.yaml`` ``compliance_officer_read_all`` permitted GET on resource
type ``"*"`` -- every resource, present and future. Harmless today only because few
routes are ABAC-only; the first ABAC-only GET route for anything (a proposal draft, a
tenant, a project, a new canvas) would have been readable by every compliance officer.
And a resource evaluated with NO type (``tools/security/pdp_client.py`` sends only a
resource_id) matched ``"*"`` too.

Now the rule names its resources: the platform's compliance artifacts, i.e. the OSCAL
artifact types ``tools/db/init_icdev_db.py`` declares for ``oscal_artifacts``
(ssp, poam, assessment_results, assessment_plan, component_definition, catalog,
profile). Anything else falls to the engine's default DENY unless another rule grants
it. (``auditor_readonly`` / ``viewer_readonly`` keep ``"*"`` -- not in scope here.)
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

from tools.security.abac_engine import PDP

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "args" / "security_config.yaml"


def _policy():
    policies = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))["abac_policies"]
    (rule,) = [p for p in policies if p["name"] == "compliance_officer_read_all"]
    return rule


def _oscal_types():
    sql = (ROOT / "tools" / "db" / "init_icdev_db.py").read_text(encoding="utf-8")
    m = re.search(r"artifact_type TEXT NOT NULL CHECK\(artifact_type IN \(([^)]*)\)\),\n[^\n]*\n?", sql)
    return set(re.findall(r"'([a-z_]+)'", m.group(1)))


def _engine():
    # only the rule under test, so other rules cannot mask what it grants
    return PDP(policies=[_policy()])


CO = {"role": "compliance_officer"}


def test_the_rule_names_the_oscal_compliance_artifacts_not_everything():
    rtype = _policy()["resource"]["type"]
    assert rtype != "*" and isinstance(rtype, list)
    assert set(rtype) == _oscal_types() and "ssp" in rtype


@pytest.mark.parametrize("rtype", ["ssp", "poam", "assessment_results", "catalog"])
def test_a_compliance_officer_reads_compliance_artifacts(rtype):
    assert _engine().evaluate(CO, {"type": rtype}, "GET").permit is True


@pytest.mark.parametrize("rtype", ["proposal_draft", "proposal_section", "tenant", "project",
                                   "a_future_canvas_resource"])
def test_a_compliance_officer_does_not_read_everything(rtype):
    assert _engine().evaluate(CO, {"type": rtype}, "GET").permit is False


def test_a_resource_with_no_type_is_not_covered():
    assert _engine().evaluate(CO, {"resource_id": "x"}, "GET").permit is False


def test_still_read_only():
    assert _engine().evaluate(CO, {"type": "ssp"}, "POST").permit is False


def test_the_policy_file_has_its_packaged_twin():
    twin = ROOT / "icdev" / "data" / "args" / "security_config.yaml"
    assert twin.read_bytes() == CONFIG.read_bytes()
