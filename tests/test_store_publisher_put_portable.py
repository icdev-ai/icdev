# CUI // SP-CTI
"""store_publisher.synthetic._put works where O_DIRECTORY / O_NOFOLLOW / dir_fd do not exist (Windows).

qa-fail-store-publisher-o-directory: the e2e seed crashed on Windows with ``AttributeError: module 'os' has no
attribute 'O_DIRECTORY'``. The portable branch is forced here on every OS, so this file runs on Windows CI too.
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from tools.store_publisher import synthetic


@pytest.fixture
def no_dir_fd(monkeypatch):
    monkeypatch.setattr(os, "supports_dir_fd", set())


def test_put_writes_nested_file_without_dir_fd(no_dir_fd, tmp_path):
    synthetic._put(tmp_path, "pkg/src/server.py", "SYNTHETIC\n")
    synthetic._put(tmp_path, "pkg/src/server.py", "SYNTHETIC again\n")     # truncated, not appended
    assert (tmp_path / "pkg" / "src" / "server.py").read_bytes() == b"SYNTHETIC again\n"


def test_put_refuses_a_linked_directory_without_dir_fd(no_dir_fd, tmp_path, monkeypatch):
    (tmp_path / "linked").mkdir()
    monkeypatch.setattr(synthetic, "_is_link", lambda p: Path(p).name == "linked")
    with pytest.raises(OSError):
        synthetic._put(tmp_path, "linked/prompt.md", "x")
    assert not (tmp_path / "linked" / "prompt.md").exists()


def test_put_refuses_a_linked_root_and_dotdot_without_dir_fd(no_dir_fd, tmp_path, monkeypatch):
    with pytest.raises(OSError):
        synthetic._put(tmp_path, "../escape.md", "x")
    monkeypatch.setattr(synthetic, "_is_link", lambda p: Path(p) == tmp_path)
    with pytest.raises(OSError):
        synthetic._put(tmp_path, "a.md", "x")
    assert not (tmp_path / "a.md").exists()


def test_put_native_path_still_writes(tmp_path):
    synthetic._put(tmp_path, "pkg/a.json", "{}")
    assert (tmp_path / "pkg" / "a.json").read_text(encoding="utf-8") == "{}"
