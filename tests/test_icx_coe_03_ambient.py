# CUI // SP-CTI
"""A conformance bundle prepared and published on whatever the platform database is (icx-coe-03).

In the PG tier (ICDEV_PYTEST_PG=1, tests/pg_tier_allowlist.txt) that is PostgreSQL: the ledger
``coe_conformance_events`` with the UNIQUE(repo, prev_hash) chain and the PL/pgSQL append-only triggers migration
20261118024513 adds, and the declared step in ``wf_decision_steps``. In the normal suite it is the conftest SQLite
database (``wf_db``).

No fixture redirects the backend on PG or opens a raw connection. The ledger is append-only and may be shared, so
the bundle is built from synthetic sources this file writes, and every person is minted here.
"""
from __future__ import annotations

import json
import os
import uuid

import pytest
import yaml


def _pg() -> bool:
    return os.environ.get("ICDEV_PYTEST_PG", "").lower() in ("1", "true", "yes")


@pytest.fixture(autouse=True)
def platform_db(request):
    """The conftest SQLite platform DB (it carries every table), unless this is the PG tier."""
    if _pg():
        return None
    return request.getfixturevalue("wf_db")


@pytest.fixture(autouse=True)
def synthetic_third_repo(monkeypatch, tmp_path):
    """A declared repo that adopted no standard and has no source (xit-rm-07).

    ICDEV[FT] played this part until it was decoupled from ICDev; the clauses it exercised -- a standard
    not adopted is not_applicable, a repo with nothing to read is UNVERIFIED, never zero -- still need a
    repo, so this one is synthetic and exists only for the test."""
    from tools.idp import conformance

    real = conformance.load_config
    cfg = yaml.safe_load((conformance.BASE_DIR / conformance.CONFIG_RELPATH).read_text(encoding="utf-8"))
    cfg["repos"]["syn"] = {"name": "ICDEV[SYN] (synthetic)", "remote": "github:example/syn",
                           "git": {"path": str(tmp_path / "no-checkout"), "ref": "origin/main"},
                           "ci": "github-actions", "ci_workflow": "SYN CI", "standards": [], "exemption_repo": "syn"}
    path = tmp_path / "coe_conformance.yaml"
    path.write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
    monkeypatch.setattr(conformance, "load_config", lambda p=None: real(p or path))


def _rollback_close(conn):
    try:
        conn.rollback()
    except Exception:  # noqa: BLE001
        pass
    conn.close()


def test_a_bundle_prepared_and_published_on_the_platform_database(tmp_path, monkeypatch):
    from tools.db.storage import get_connection
    from tools.idp import conformance as c

    run = uuid.uuid4().hex[:8]
    preparer = {"id": f"u-coe03-amb-{run}-preparer", "role": "reviewer"}    # labelled test persons (synthetic)
    publisher = {"id": f"u-coe03-amb-{run}-publisher", "role": "reviewer"}
    git = {"schema": "icdev-it/git-history/v1", "repo": "syn", "ref": "origin/main", "head": "a" * 40,
           "since": "2026-10-19T00:00:00Z", "until": "2026-11-18T00:00:00Z", "reverts": [],
           "merges": [{"sha": f"{run}{'b' * 32}", "merged_at": "2026-11-10T00:00:00Z", "ai": True, "card": None,
                       "commits": [{"sha": "c" * 40, "authored_at": "2026-11-09T22:00:00Z", "ai": True}]}]}
    (tmp_path / "syn.git.json").write_text(json.dumps(git))
    monkeypatch.setenv("ICDEV_COE_SOURCES_DIR", str(tmp_path))
    monkeypatch.setenv("ICDEV_COE_LIVE_GIT", "0")
    prep = c.prepare("syn", preparer, as_of="2026-11-17")
    digest = prep["content_digest"]
    with pytest.raises(c.ConformanceRefused) as exc:
        c.publish("syn", decision="publish", reason="mine", read_digest=digest, actor=preparer)
    assert exc.value.code == "separation"
    out = c.publish("syn", decision="publish", reason="Ambient (synthetic).", read_digest=digest, actor=publisher)
    assert out["event"] == "published" and out["bundle"]["publication"]["signed_by"] == publisher["id"]
    b = c.published_bundle("syn")
    assert b["content_digest"] == digest and c.validate(b) == []
    m = b["delivery"]["metrics"]
    assert m["lead_time"]["value"] == 2.0 and m["change_failure_rate"]["status"] == "unverified"
    rows = [r for r in c.read_events(repo="syn") if r["content_digest"] == digest]
    assert [r["event"] for r in rows][-2:] == ["prepared", "published"]
    assert c.chain(c.read_events(repo="syn"))["_problems"] == []
    conn = get_connection()
    try:
        steps = conn.execute("SELECT template_id, actor FROM wf_decision_steps WHERE subject = %s AND actor = %s",
                             ("conformance:syn", publisher["id"])).fetchall()
        assert [tuple(r) for r in steps] == [("decl-wft-coe-conformance-publish", publisher["id"])]
        with pytest.raises(Exception, match="append-only"):
            conn.execute("UPDATE coe_conformance_events SET reason = 'x' WHERE event_id = %s", (out["event_id"],))
    finally:
        _rollback_close(conn)
    conn = get_connection()
    try:
        with pytest.raises(Exception, match="append-only"):
            conn.execute("DELETE FROM coe_conformance_events WHERE event_id = %s", (out["event_id"],))
    finally:
        _rollback_close(conn)
