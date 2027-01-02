"""tokopt-hyg-06: network/db/init_db.py stays split, and keeps its surface."""
from pathlib import Path

from tools.network.db import init_db

DB_DIR = Path(__file__).resolve().parents[2] / "tools" / "network" / "db"
MAX_LINES = 2000

# Names other modules and tests take from init_db (tokopt-hyg-06 consumer scan).
USED_NAMES = (
    "DB_PATH", "SCHEMA", "TEMPLATES", "ENCLAVE_SNIPPETS", "_CHECK_SITES", "_NC_BACKEND",
    "_ensure_ndc_audit", "_iter_string_checks", "_reconcile_traffic_flow_zones",
    "get_connection", "init_db", "repair_check_constraints", "_node", "_edge",
)


def test_every_init_db_module_is_under_the_size_cap():
    parts = sorted(DB_DIR.glob("init_db*.py"))
    assert len(parts) > 1, "init_db.py is no longer split"
    too_big = {p.name: n for p in parts if (n := len(p.read_text(encoding="utf-8").splitlines())) >= MAX_LINES}
    assert not too_big


def test_entry_point_reexports_the_used_names():
    assert [n for n in USED_NAMES if not hasattr(init_db, n)] == []


def test_seed_lists_and_schema_are_assembled_from_every_part():
    from tools.network.db import init_db_enclave_1, init_db_enclave_2, init_db_schema_1, init_db_schema_2

    assert init_db.ENCLAVE_SNIPPETS == (
        init_db_enclave_1.ENCLAVE_SNIPPETS_PART_1 + init_db_enclave_2.ENCLAVE_SNIPPETS_PART_2
    )
    segments = init_db_schema_1.SCHEMA_PART_1 + init_db_schema_2.SCHEMA_PART_2
    assert [x for x in segments if x not in init_db._SCHEMA_TEMPLATE] == []
    assert len(segments) == len(init_db._KEPT_TABLES_1) + len(init_db._KEPT_TABLES_2) + 2
    assert len(init_db.TEMPLATES) == len({t["id"] for t in init_db.TEMPLATES}) == 89
    assert len(init_db.ENCLAVE_SNIPPETS) == 26


# ── tools that read init_db by name must also see the init_db_*.py parts ──────


def _split_tree(tmp_path: Path) -> Path:
    db = tmp_path / "tools" / "demo_canvas" / "db"
    db.mkdir(parents=True)
    (db / "init_db.py").write_text("# entry point\n", encoding="utf-8")
    (db / "init_db_schema_1.py").write_text(
        'SCHEMA = "CREATE TABLE IF NOT EXISTS demo_audit (id TEXT);"\n', encoding="utf-8"
    )
    return tmp_path


def test_edge_deriver_attributes_a_parts_ddl_to_the_entry_point(tmp_path):
    from tools.awareness import edge_deriver

    sources = [(p.name, rel) for p, rel, _ in edge_deriver._ddl_sources(_split_tree(tmp_path))]
    assert ("init_db_schema_1.py", "tools/demo_canvas/db/init_db.py") in sources


def test_component_indexer_lists_a_parts_tables(tmp_path):
    from tools.awareness import component_indexer

    root = _split_tree(tmp_path)
    node = component_indexer._parse_canvas_module(root / "tools" / "demo_canvas", root)
    assert node.extra["db_tables"] == ["demo_audit"]


def test_append_only_census_sees_a_parts_audit_table(tmp_path):
    from tools.ci import append_only_census

    assert "demo_audit" in append_only_census.scan(_split_tree(tmp_path))["tables"]


def test_a_changed_part_triggers_the_schema_ownership_check():
    from tools.workflow.coherence_checker import HEAVY_CHECKS

    changed = "tools/demo_canvas/db/init_db_schema_1.py"
    assert any(t in changed for t in HEAVY_CHECKS["schema_ownership"])
