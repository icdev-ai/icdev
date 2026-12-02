# CUI // SP-CTI
"""preapply_gate --cost-report: an ICDEV[TBM] cost-check report fills cost_per_month.

Without it a Terraform plan carries no price, every row read cost_per_month=0 and
high_cost_cui_resources.iqe could never fire. The report shape is the TBM parent's
`python -m icdev_tbm cost-check plan.json --json` output (changes[].address /
after_micros, plan_sha256, price_book, citation.classification); values here are
SYNTHETIC.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from tools.infra_canvas.preapply_gate import run_gate

ROOT = Path(__file__).resolve().parents[2]


def _plan() -> dict:
    tags = {"Classification": "CUI", "Project": "x", "Environment": "prod"}
    return {"resource_changes": [
        {"address": "aws_instance.db", "type": "aws_instance",
         "provider_name": "registry.terraform.io/hashicorp/aws",
         "change": {"actions": ["create"], "before": None, "after": {"instance_type": "r5.4xlarge", "tags": tags}}},
        {"address": "aws_elasticache_cluster.c", "type": "aws_elasticache_cluster",
         "provider_name": "registry.terraform.io/hashicorp/aws",
         "change": {"actions": ["create"], "before": None, "after": {"node_type": "cache.m5.large", "tags": tags}}},
    ]}


def _report(sha: str = "abc", micros: int = 912_000_000) -> dict:
    return {"plan_sha256": sha,
            "changes": [{"address": "aws_instance.db", "after_micros": micros},
                        {"address": "aws_elasticache_cluster.c", "after_micros": None}],
            "price_book": {"name": "govcloud", "basis": "public_list", "as_of": "2026-11-28",
                           "discount": {"pct": "38", "source": "negotiated"}},
            "citation": {"classification": "contract_pricing"}}


def _checks(result: dict) -> set[str]:
    return {v["check"] for v in result["violations"]}


def test_without_a_report_cost_checks_cannot_fire_and_the_gate_says_so():
    r = run_gate(_plan())
    assert "high_cost_cui_resources" not in _checks(r)
    assert r["cost"] == {"source": None, "applied": False}


def test_report_prices_the_plan_and_the_high_cost_cui_check_fires():
    r = run_gate(_plan(), _report(), "abc")
    assert "high_cost_cui_resources" in _checks(r)
    assert r["cost"]["applied"] and r["cost"]["priced"] == 1
    assert r["cost"]["unpriced"] == ["aws_elasticache_cluster.c"]          # listed, never a silent 0
    assert r["cost"]["classification"] == "contract_pricing"


def test_cheap_resource_does_not_fire():
    r = run_gate(_plan(), _report(micros=120_000_000), "abc")
    assert "high_cost_cui_resources" not in _checks(r)


def test_report_for_a_different_plan_fails_the_gate():
    r = run_gate(_plan(), _report(sha="other"), "abc")
    assert "cost_report_plan_mismatch" in _checks(r) and r["gate"] == "fail"
    assert not r["cost"]["applied"]


def test_malformed_report_fails_the_gate():
    r = run_gate(_plan(), {"verdict": "pass"}, "abc")
    assert "cost_report_shape" in _checks(r)


def test_summary_never_echoes_the_negotiated_discount_or_prices():
    text = json.dumps(run_gate(_plan(), _report(), "abc")["cost"])
    assert "38" not in text and "912" not in text and "discount" not in text


def test_cli_verifies_the_plan_hash(tmp_path):
    import hashlib

    plan_p = tmp_path / "plan.json"
    plan_p.write_text(json.dumps(_plan()), encoding="utf-8")
    sha = hashlib.sha256(plan_p.read_bytes()).hexdigest()
    rep_p = tmp_path / "cost.json"
    for named, expect in ((sha, "high_cost_cui_resources"), ("stale", "cost_report_plan_mismatch")):
        rep_p.write_text(json.dumps(_report(sha=named)), encoding="utf-8")
        out = subprocess.run([sys.executable, str(ROOT / "tools/infra_canvas/preapply_gate.py"),
                              "--cost-report", str(rep_p), str(plan_p)],
                             capture_output=True, text=True, encoding="utf-8", cwd=ROOT, check=False)
        assert expect in {v["check"] for v in json.loads(out.stdout)["violations"]}, out.stderr
