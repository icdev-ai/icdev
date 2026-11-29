# CUI // SP-CTI
"""tbm-it-tags-01 — cost-allocation tags/labels and the ICDEV[TBM] price catalogue.

#7  Generated Terraform carried Project / Environment / Classification only and
    generated pods carried no cost labels, so nothing ICDEV built could be
    allocated to who pays for it (ICDEV[TBM], OpenCost, the CSPs' cost tools).
#6b mc_cloud_instances had spot / reserved / savings-plan columns and NO
    on-demand price; nothing wrote any of them. The ICDEV[TBM] parent publishes a
    public-list catalogue (icdev_tbm.price_catalog/1) this canvas now reads.

All values are SYNTHETIC.
"""
from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _files(paths: list[str]) -> dict[str, str]:
    return {Path(p).name: Path(p).read_text(encoding="utf-8") for p in paths}


# ── #7 Terraform ──────────────────────────────────────────────────────────────


def test_aws_default_tags_carry_cost_allocation_and_config_values_become_defaults(tmp_path):
    from tools.infra import terraform_generator as aws

    out = _files(aws.generate_base(str(tmp_path), {"project_name": "p1", "cost_center": "CC300",
                                                   "owner": "ops-lead", "application": "Mission Portal"}))
    tags = out["provider.tf"].split("default_tags", 1)[1]
    for tag, var in (("CostCenter", "cost_center"), ("Owner", "owner"), ("Application", "application")):
        assert re.search(rf"{tag}\s+= var\.{var}\b", tags)
    assert 'default     = "CC300"' in out["variables.tf"] and 'default     = "Mission Portal"' in out["variables.tf"]


def test_unconfigured_cost_tags_are_required_variables_never_a_fake_default(tmp_path):
    from tools.infra import terraform_generator as aws

    var_tf = _files(aws.generate_base(str(tmp_path), {"project_name": "p1"}))["variables.tf"]
    for key in ("cost_center", "owner", "application"):
        block = var_tf.split(f'variable "{key}"', 1)[1].split("\n}\n", 1)[0]
        assert "default" not in block and f"length(trimspace(var.{key})) > 0" in block


def test_gcp_labels_carry_cost_allocation_and_invalid_label_values_are_refused(tmp_path):
    from tools.infra import terraform_generator_gcp as gcp

    out = _files(gcp.generate_base(str(tmp_path), {"project_name": "p1", "cost_center": "cc300"}))
    labels = out["provider.tf"].split("default_labels", 1)[1]
    assert "cost_center    = var.cost_center" in labels and "application    = var.application" in labels
    assert 'regex("^[a-z0-9_-]{1,63}$", var.owner)' in out["variables.tf"]
    with pytest.raises(ValueError, match="GCP label"):
        gcp.generate_base(str(tmp_path / "bad"), {"cost_center": "CC 300"})


@pytest.mark.parametrize("modname", ["terraform_generator_azure", "terraform_generator_oci"])
def test_azure_and_oci_modules_receive_the_cost_tags(tmp_path, modname):
    mod = importlib.import_module(f"tools.infra.{modname}")
    main = _files(mod.generate_base(str(tmp_path), {"project_name": "p1"}))["main.tf"]
    assert "cost_tags = merge(var.common_tags, {" in main and "CostCenter  = var.cost_center" in main
    body = main.split("})\n}\n", 1)[1]                      # everything after the locals block
    assert "var.common_tags" not in body and body.count("local.cost_tags") >= 4


# ── #7 Kubernetes + Helm ──────────────────────────────────────────────────────


def test_k8s_generator_pod_labels_carry_cost_allocation_only_when_configured(tmp_path):
    import yaml

    from tools.infra import k8s_generator as k

    def pod_labels(cfg, d):
        f = [p for p in k.generate_deployment(str(tmp_path / d), cfg) if p.endswith(".yaml")][0]
        return yaml.safe_load(Path(f).read_text(encoding="utf-8"))["spec"]["template"]["metadata"]["labels"]

    got = pod_labels({"name": "web", "cost_center": "CC300", "owner": "ops-lead", "application": "mission-portal"}, "a")
    assert (got["cost-center"], got["owner"], got["app.kubernetes.io/part-of"]) == ("CC300", "ops-lead", "mission-portal")
    assert "cost-center" not in pod_labels({"name": "web"}, "b")              # absent, never invented
    with pytest.raises(ValueError, match="label value"):
        pod_labels({"name": "web", "cost_center": "CC 300"}, "c")


def test_helm_pod_templates_use_pod_labels_and_selectors_stay_immutable():
    tpl_dir = ROOT / "deploy" / "helm" / "templates"
    text = "\n".join(p.read_text(encoding="utf-8") for p in tpl_dir.glob("*.yaml"))
    assert 'define "icdev.costLabels"' in text and 'define "icdev.podLabels"' in text
    assert re.findall(r'\n( *)labels:\n\1  \{\{- include "icdev\.podLabels"', text)          # pod templates
    assert not re.search(r'(matchLabels|selector):\n\s*\{\{- include "icdev\.podLabels"', text)  # selectors untouched
    assert not re.search(r'\n( *)labels:\n\1  \{\{- include "icdev\.selectorLabels"', text)   # no pod template missed
    import yaml
    alloc = yaml.safe_load((ROOT / "deploy" / "helm" / "values.yaml").read_text(encoding="utf-8"))["global"]["costAllocation"]
    assert alloc == {"costCenter": "", "owner": "", "application": ""}


# ── #6b TBM price catalogue ───────────────────────────────────────────────────


def _catalog(**over) -> dict:
    cat = {"format": "icdev_tbm.price_catalog/1", "book": "govcloud", "basis": "public_list", "as_of": "2026-11-28",
           "currency": "USD", "hours_per_month": 730, "source": "SYNTHETIC test book",
           "items": [
               {"csp": "aws", "region": "us-gov-west-1", "resource": "aws_instance", "sku": "t3.micro",
                "unit": "hour", "price": "0.0122"},
               {"csp": "aws", "region": "us-gov-west-1", "resource": "aws_instance", "sku": "t3.small",
                "unit": "hour", "price": "0.0244"},
               {"csp": "aws", "region": "us-east-1", "resource": "aws_instance", "sku": "t3.small",
                "unit": "hour", "price": "0.0208"},                         # same SKU, other region: ambiguous
               {"csp": "azure", "region": "usgovvirginia", "resource": "azurerm_linux_virtual_machine",
                "sku": "Standard_D2s_v5", "unit": "hour", "price": "0.121"},
               {"csp": "aws", "region": "us-gov-west-1", "resource": "aws_instance", "sku": "zz9.huge",
                "unit": "hour", "price": "9.9"},                            # not in the table
               {"csp": "aws", "region": "us-gov-west-1", "resource": "aws_ebs_volume", "sku": "gp3",
                "unit": "gb_month", "price": "0.096"},                      # not compute: ignored
           ]}
    cat.update(over)
    return cat


@pytest.fixture
def mc(tmp_path, monkeypatch):
    monkeypatch.setenv("ICDEV_CANVAS_STORAGE_BACKEND", "sqlite")
    monkeypatch.setenv("ICDEV_STORAGE_BACKEND", "sqlite")
    monkeypatch.setenv("MC_DB_PATH", str(tmp_path / "migration_canvas.db"))
    monkeypatch.delenv("ICDEV_TBM_PRICE_CATALOG", raising=False)
    from tools.migration_canvas.db.init_db import get_connection, init_db

    init_db()
    return get_connection


def _price(get_conn, prov, itype):
    c = get_conn()
    try:
        r = c.execute("SELECT on_demand_price, price_source, price_as_of FROM mc_cloud_instances "
                      "WHERE provider=%s AND instance_type=%s", (prov, itype)).fetchone()
        return tuple(r) if r else None
    finally:
        c.close()


def test_catalogue_fills_on_demand_price_and_reports_what_it_could_not(mc):
    from tools.migration_canvas import server_migration as sm

    rep = sm.apply_price_catalog(_catalog())
    assert rep["status"] == "ok" and rep["priced"] == 2
    assert rep["ambiguous"] == ["aws:t3.small"] and rep["unmatched"] == ["aws:zz9.huge"]
    assert rep["ignored_non_compute"] == 1
    price, source, as_of = _price(mc, "aws", "t3.micro")
    assert price == pytest.approx(0.0122) and as_of == "2026-11-28" and "us-gov-west-1" in source
    assert _price(mc, "aws", "t3.small")[0] is None                      # ambiguous: never guessed
    assert _price(mc, "azure", "Standard_D2s_v5")[0] == pytest.approx(0.121)


@pytest.mark.parametrize("bad,match", [
    ({"format": "something/2"}, "format"),
    ({"basis": "negotiated"}, "public_list"),
    ({"currency": "EUR"}, "USD"),
    ({"items": [{"csp": "aws", "resource": "aws_instance", "sku": "t3.micro", "unit": "hour", "price": "-1"}]},
     "non-positive"),
])
def test_catalogue_that_is_not_public_list_usd_is_refused(mc, bad, match):
    from tools.migration_canvas import server_migration as sm

    with pytest.raises(sm.PriceCatalogError, match=match):
        sm.apply_price_catalog(_catalog(**bad))
    assert _price(mc, "aws", "t3.micro")[0] is None


def test_env_var_path_and_airgap_sync_apply_the_catalogue(mc, tmp_path, monkeypatch):
    from tools.migration_canvas import server_migration as sm

    assert sm.apply_price_catalog()["status"] == "not_configured"
    f = tmp_path / "catalog.json"
    f.write_text(json.dumps(_catalog()), encoding="utf-8")
    monkeypatch.setenv("ICDEV_TBM_PRICE_CATALOG", str(f))
    monkeypatch.setattr(sm, "_is_online", lambda: False)
    out = sm.sync_cloud_catalog()
    assert out["status"] == "airgap" and out["price_catalog"]["priced"] == 2


def test_on_demand_ranking_uses_the_list_price_and_keeps_unpriced_rows(mc):
    from tools.migration_canvas import server_migration as sm

    sm.apply_price_catalog(_catalog())
    rows = sm.get_cloud_instances_advanced(provider="aws", pricing_model="on_demand")
    priced = [r for r in rows if r["effective_price"] is not None]
    assert priced and priced[0]["instance_type"] == "t3.micro"
    assert rows.index(priced[-1]) < len(priced)                          # priced rows first
    assert any(r["effective_price"] is None for r in rows)               # unpriced kept, never $0


def test_pg_migration_adds_exactly_the_three_columns():
    up = ROOT / "tools" / "db" / "migrations" / "20261129161809_mc_cloud_instances_on_demand_price" / "up.py"
    spec = importlib.util.spec_from_file_location("m_20261129161809", str(up))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert [c for c, _ in mod.NEW_COLUMNS] == ["on_demand_price", "price_source", "price_as_of"]
    from tools.migration_canvas.db.init_db import _GAP_FILL_ALTER

    canvas = {c for t, c, _ in _GAP_FILL_ALTER if t == "mc_cloud_instances"}
    assert {c for c, _ in mod.NEW_COLUMNS} <= canvas                     # both populations get the same shape
