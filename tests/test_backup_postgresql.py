# CUI // SP-CTI
"""Backing up ICDEV on PostgreSQL backs up PostgreSQL -- and never leaks the password (svc-fu-03).

`tools/db/backup.py --backup` always called backup_sqlite(): on a PostgreSQL
deployment it copied the stale data/icdev.db and reported success, and nothing
called backup_postgresql() at all. That path, once reached, put the DSN --
password included -- on the pg_dump command line (readable via `ps`) and into
the backup's .meta.json, the result and the audit row.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

import tools.db.backup as backup_cli
from tools.db import backup_manager as bm

SECRET = "s3cr3t!pw"
URL = f"postgresql://icdev:{SECRET.replace('!', '%21')}@127.0.0.1:5432/icdev"


@pytest.fixture()
def fake_pg(monkeypatch):
    calls = []

    def fake_run(cmd, capture_output=True, text=True, check=True, env=None):
        calls.append({"cmd": cmd, "env": env or {}})
        if cmd[0] == "pg_dump":
            Path(cmd[cmd.index("-f") + 1]).write_text("-- dump\n", encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(bm.subprocess, "run", fake_run)
    monkeypatch.setattr(bm, "_log_audit", lambda *a, **k: None)
    return calls


def test_the_password_never_reaches_argv_the_meta_file_or_the_result(tmp_path, fake_pg):
    result = bm.BackupManager().backup_postgresql(URL, output_dir=tmp_path)
    call = fake_pg[0]
    assert SECRET not in " ".join(call["cmd"]) and "%21" not in " ".join(call["cmd"])
    assert call["env"]["PGPASSWORD"] == SECRET
    meta = next(tmp_path.glob("*.meta.json")).read_text(encoding="utf-8")
    assert SECRET not in meta and SECRET not in json.dumps(result)
    assert result["db_path"] == "postgresql://icdev@127.0.0.1:5432/icdev"


def test_a_restore_keeps_the_password_out_of_argv_and_stops_on_the_first_error(tmp_path, fake_pg):
    dump = tmp_path / "icdev_x.sql.bak"
    dump.write_text("-- dump\n", encoding="utf-8")
    bm.BackupManager().restore_postgresql(dump, URL)
    call = fake_pg[0]
    assert SECRET not in " ".join(call["cmd"]) and call["env"]["PGPASSWORD"] == SECRET
    assert "ON_ERROR_STOP=1" in call["cmd"]


def _cli(monkeypatch, *argv):
    monkeypatch.setattr(sys, "argv", ["backup.py", *argv])
    monkeypatch.setattr(backup_cli, "_load_env", lambda: None)
    backup_cli.main()


def test_on_postgresql_the_cli_backs_up_postgresql_not_the_sqlite_file(tmp_path, fake_pg, monkeypatch, capsys):
    for var in ("ICDEV_DATABASE_URL",):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("ICDEV_STORAGE_BACKEND", "postgresql")
    monkeypatch.setenv("ICDEV_PG_PASSWORD", SECRET)
    monkeypatch.setattr(bm.BackupManager, "backup_sqlite",
                        lambda *a, **k: pytest.fail("backed up the SQLite file on a PostgreSQL deployment"))
    _cli(monkeypatch, "--backup", "--output-dir", str(tmp_path), "--json")
    assert fake_pg and fake_pg[0]["cmd"][0] == "pg_dump"
    assert SECRET not in capsys.readouterr().out


def test_on_sqlite_the_cli_still_backs_up_the_sqlite_file(tmp_path, monkeypatch):
    monkeypatch.delenv("ICDEV_DATABASE_URL", raising=False)
    monkeypatch.setenv("ICDEV_STORAGE_BACKEND", "sqlite")
    assert backup_cli._pg_url_from_env() is None


def test_a_live_postgresql_restore_needs_yes(tmp_path, fake_pg, monkeypatch):
    monkeypatch.setenv("ICDEV_DATABASE_URL", URL)
    dump = tmp_path / "icdev_x.sql.bak"
    dump.write_text("-- dump\n", encoding="utf-8")
    with pytest.raises(SystemExit) as exc:
        _cli(monkeypatch, "--restore", "--backup-file", str(dump), "--json")
    assert exc.value.code == 1 and fake_pg == []
    _cli(monkeypatch, "--restore", "--backup-file", str(dump), "--yes", "--json")
    assert fake_pg and fake_pg[0]["cmd"][0] == "psql"
