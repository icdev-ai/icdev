# CUI // SP-CTI
"""The CLI bridge is available only when the binary that RUNS exists (svc-fu-04).

On a host with no Claude Code, a bridge-first routing chain must fall through to
the next model. Availability checked the configured ``cli_binary`` while the
subprocess backend executed ``ICDEV_CLI_BRIDGE_BINARY`` -- two answers to "which
claude", so availability could say yes for a binary execution never uses.
"""
from __future__ import annotations

import shutil

import pytest

from tools.llm.cli_bridge import cli_provider
from tools.llm.cli_bridge.cli_provider import CLILLMProvider


@pytest.fixture()
def subprocess_backend(monkeypatch):
    monkeypatch.setattr(cli_provider, "resolve_backend", lambda configured: cli_provider.BACKEND_SUBPROCESS)


def _which(present):
    return lambda name: f"/usr/bin/{name}" if name in present else None


def test_availability_follows_the_binary_the_backend_executes(monkeypatch, subprocess_backend):
    monkeypatch.setattr(shutil, "which", _which({"claude"}))
    monkeypatch.setenv("ICDEV_CLI_BRIDGE_BINARY", "/nonexistent/claude")
    assert CLILLMProvider(cli_binary="claude").check_availability("claude-cli") is False


def test_no_claude_on_the_host_means_unavailable(monkeypatch, subprocess_backend):
    monkeypatch.setattr(shutil, "which", _which(set()))
    monkeypatch.delenv("ICDEV_CLI_BRIDGE_BINARY", raising=False)
    assert CLILLMProvider().check_availability("claude-cli") is False


def test_a_present_executed_binary_is_available(monkeypatch, subprocess_backend):
    monkeypatch.setattr(shutil, "which", _which({"claude-pinned"}))
    monkeypatch.setenv("ICDEV_CLI_BRIDGE_BINARY", "claude-pinned")
    assert CLILLMProvider(cli_binary="claude").check_availability("claude-cli") is True


def test_the_mailbox_backend_keeps_the_configured_check(monkeypatch):
    monkeypatch.setattr(cli_provider, "resolve_backend", lambda configured: cli_provider.BACKEND_MAILBOX)
    monkeypatch.setattr(shutil, "which", _which({"claude"}))
    monkeypatch.setenv("ICDEV_CLI_BRIDGE_BINARY", "/nonexistent/claude")
    assert CLILLMProvider(cli_binary="claude").check_availability("claude-cli") is True
