# CUI // SP-CTI
"""Rollback for 20261201032850 — delegates to up.py's ``down`` so the DDL lives in ONE place."""
from __future__ import annotations

import importlib.util
from pathlib import Path


def down(conn):
    up_py = Path(__file__).with_name("up.py")
    spec = importlib.util.spec_from_file_location("migration_20261201032850_up", str(up_py))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.down(conn)
