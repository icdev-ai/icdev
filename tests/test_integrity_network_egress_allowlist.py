# CUI // SP-CTI
"""Regression: ``known_safe_network_egress_modules`` is consulted by Mode A (task-fb723d8306).

Before this, ``_unauthorized_findings`` had allowlists for filesystem, crypto,
obfuscation, serialization and dynamic_code — and none for ``network_egress``.
A reviewed, requirement-backed outbound call therefore had no way to be
recorded as authorized: assessment 18 re-raised the GovLift integration health
probe (``migration_canvas/govlift/integrations.py:208``) on every 6h sweep.

Pure: no DB, no scanner shell-out.
"""
import tools.genesis.reflexes.integrity_monitor as monitor
import tools.integrity.intent_reconciler as ir


def _rec(path, cap="network_egress", line=208):
    return {
        "capability_type": cap,
        "file_path": path,
        "line_start": line,
        "line_end": line,
        "api": "socket.create_connection",
        "function": "probe_integration",
        "evidence": {"api": "socket.create_connection"},
    }


def _files(findings):
    return {(f["file_path"], f["detail"]["capability_type"]) for f in findings}


def test_listed_module_egress_is_suppressed_and_only_egress(monkeypatch):
    monkeypatch.setattr(
        ir,
        "_SAFE_NETWORK_EGRESS_MODULES",
        frozenset({"migration_canvas/govlift/integrations.py"}),
    )
    records = [
        _rec("migration_canvas/govlift/integrations.py"),
        _rec("migration_canvas\\govlift\\integrations.py"),  # Windows separators
        _rec("migration_canvas/govlift/integrations.py", cap="process_exec"),
        _rec("other/integrations.py"),
    ]
    got = _files(ir._unauthorized_findings(records, allowed=set()))
    # The allowlist excuses ONE capability in ONE file — never the file.
    assert ("migration_canvas/govlift/integrations.py", "process_exec") in got
    assert ("other/integrations.py", "network_egress") in got
    assert not any(
        cap == "network_egress" and "govlift" in path.replace("\\", "/")
        for path, cap in got
    )


def test_match_is_on_a_path_segment_boundary(monkeypatch):
    monkeypatch.setattr(
        ir,
        "_SAFE_NETWORK_EGRESS_MODULES",
        frozenset({"govlift/integrations.py"}),
    )
    assert ir._is_safe_network_egress_module("govlift/integrations.py")
    assert ir._is_safe_network_egress_module("tools/migration_canvas/govlift/integrations.py")
    assert not ir._is_safe_network_egress_module("evil_govlift/integrations.py")
    assert not ir._is_safe_network_egress_module(None)


def test_shipped_config_authorizes_the_govlift_probe():
    mods = ir._load_safe_network_egress_modules()
    assert "migration_canvas/govlift/integrations.py" in mods
    assert "tools/migration_canvas/govlift/integrations.py" in mods


def test_monitor_cards_name_the_network_egress_allowlist():
    """Future network_egress cards point the reviewer at the list that now exists."""
    assert monitor._ALLOWLIST_KEY["network_egress"] == "known_safe_network_egress_modules"
    assert "known_safe_network_egress_modules" in monitor._ALLOWLIST_VERIFY["network_egress"]
