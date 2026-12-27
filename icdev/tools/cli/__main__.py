#!/usr/bin/env python3
# CUI // SP-CTI
"""`icdev` dispatcher — routes subcommands to the right module.

Subcommands:
  icdev init [target]              Scaffold a new project from bootstrap
  icdev enable <name> [<name>...]  Turn on canvas / subsystem toggles in .env
  icdev disable <name> [...]       Turn off canvas / subsystem toggles
  icdev status                     Show which canvases / subsystems are on
  icdev list                       List all supported toggles

Each subcommand has its own `--help`; for backward compat a bare `icdev`
shows the subcommand index.
"""

from __future__ import annotations

import sys


USAGE = """\
Usage: icdev <subcommand> [args]

Subcommands:
  init [target]            Scaffold a new ICDEV(TM) project (CLAUDE.md + FORGE
                           data + .claude/ + .env). Default target: cwd.
  scaffold canvas <key>    Generate a new canvas from a Jinja2 template.
  scaffold child-app <key> Generate a new child app from a Jinja2 template.
  profile list             List enterprise core profiles.
  profile show [<name>]     Show active/core profile details.
  profile apply <name>     Apply a profile's env overrides to .env.
  enable <name> [...]      Enable canvas(es) / subsystem(s) by flipping the
                           right .env flags (e.g. boundary, security, rag).
  disable <name> [...]     Disable — flip flags to false.
  setup [--plain|--json]   Interactive stdlib-only TUI to toggle every
                           registry component on/off and write .env.
  status [--json]          Report which toggles are currently on/off.
  service install|start|stop|status|enable|disable
                           Run ICDEV's services with no Claude Code present:
                           start/stop in the supported order, by the profile in
                           args/services.yaml (ICDEV_SERVICE_PROFILE); enable =
                           start at boot via systemd user units.
  list [--json]            List supported toggle names + descriptions.
  tools list [--json]      List all tools discovered by the agent runtime.
  tools bundles [--json]   List agent toolset bundles (args/agent_toolsets.yaml).
  chat [-q "query"]        Start an interactive standalone agent session
                           (--resume <ctx-id> to continue a conversation).
  sessions list|export|search
                           List / export (JSONL) / full-text search conversations.
  skills list|search|install|update
                           Manage skills via the local registry + marketplace.
  skill install|uninstall|status [--dirs auto|claude,codex,...]
                           Install the ONE cross-harness ICDEV skill into
                           ~/.agents/skills and link it into each harness.
  cron create|list|pause|resume|remove|run|runs
                           Schedule standalone-agent prompts or allowlisted
                           scripts (interval or 5-field cron).
  harness install-guard opencode|pi [--project DIR|--global]
                           Install ICDEV's PreToolUse guard as an opencode
                           plugin or a Pi extension (same checks as the
                           Claude Code hook).
  omarchy setup|status|uninstall [--dry-run] [--yes] [--start]
                           Fresh Omarchy / Arch host to a running ICDEV:
                           PostgreSQL+pgvector, .env, MCP, skill, guards,
                           systemd --user units. Idempotent.
  claude-bridge serve|status|unit [--port N]
                           Loopback OpenAI endpoint over `claude -p`: harnesses
                           without a claude.ai login reach Claude on the
                           subscription, never a metered API key.
  config get <key> [--json]
                           Print a declared policy setting as the enforcing
                           code sees it (e.g. anthropic_billing).
  config list [--json]     List the keys `config get` understands.
  audit export             Export SOC 2 (and future framework) evidence reports.
  audit tail [--follow]    Tail the audit feed (audit_trail + hook_events), or
                           --source runtime_invocations for invocation rows.
  runtime top [--surface]  Rank MCP tools / agents / personas / roles by calls,
                           with error counts and avg/max duration.
  runtime trace <corr-id>  Show every span of one agent run, joined by the run's
                           correlation id (AgentLoopResult.trace_id).
  llm doctor [--json]      vLLM endpoint status: reachability, served models,
                           max_model_len, probed tool-call support.
  llm harnesses [--llm auto|vllm|none] [--write] [--project DIR] [--json]
                           Point opencode, Pi and Codex at the same vLLM
                           endpoint (VLLM_BASE_URL); dry run without --write.
  demo seed --tenant <slug> [--canvases <c1,c2,...>]
                           Provision a demo tenant with synthetic data and
                           ICDEV_DEMO_MODE enabled (read-only banner).

Run `icdev <subcommand> --help` for subcommand-specific options.
"""


def main(argv: list[str] | None = None) -> int:
    args = list(argv if argv is not None else sys.argv[1:])

    if not args or args[0] in ("-h", "--help", "help"):
        print(USAGE)
        return 0

    sub = args[0]
    rest = args[1:]

    if sub == "init":
        from icdev.tools.cli.init import main as init_main
        # init_main reads sys.argv directly; inject rest into argv so its
        # argparse sees only the subcommand args.
        old_argv = sys.argv
        sys.argv = ["icdev init"] + rest
        try:
            return init_main()
        finally:
            sys.argv = old_argv

    if sub in ("enable", "disable", "status", "list"):
        from icdev.tools.cli.enable import main as enable_main
        return enable_main([sub] + rest)

    if sub == "setup":
        # `icdev setup` is the GUIDED wizard (OS -> LLM -> database -> RAG ->
        # Docker -> components). The original component-toggle TUI is still one
        # flag away as `--components`; the wizard hands off to it directly.
        #
        # Flags the old TUI owns (--plain/--json on components) still reach it,
        # so existing scripted usage does not break.
        if any(a in rest for a in ("--components", "--plain")):
            from icdev.tools.cli.setup import main as setup_main
            return setup_main([a for a in rest if a != "--components"])
        from icdev.tools.cli.setup_wizard import main as wizard_main
        return wizard_main(rest)

    if sub == "scaffold":
        from icdev.tools.cli.scaffold import main as scaffold_main
        return scaffold_main(rest)

    if sub == "profile":
        from icdev.tools.cli.profile import main as profile_main
        return profile_main(rest)

    if sub == "service":
        from icdev.tools.ops.service import main as service_main
        return service_main(rest)

    if sub == "tools":
        from tools.cli.tools_list import main as tools_main
        return tools_main(rest)

    if sub == "chat":
        from tools.agent_runtime.cli import chat_main
        return chat_main(rest)

    if sub == "sessions":
        from tools.agent_runtime.cli import sessions_main
        return sessions_main(rest)

    if sub == "skills":
        from tools.cli.skills import main as skills_main
        return skills_main(rest)

    if sub == "skill":
        from icdev.tools.dx.skill_install import main as skill_main
        return skill_main(rest)

    if sub == "cron":
        from tools.agent_runtime.cron import cron_main
        return cron_main(rest)

    if sub == "harness":
        from tools.cli.harness import main as harness_main
        return harness_main(rest)

    if sub == "omarchy":
        from tools.cli.omarchy import main as omarchy_main
        return omarchy_main(rest)

    if sub == "claude-bridge":
        from tools.llm.cli_bridge.http_bridge import main as bridge_main
        return bridge_main(rest)

    if sub == "config":
        from tools.cli.config import main as config_main
        return config_main(rest)

    if sub == "audit":
        from tools.cli.audit import main as audit_main
        return audit_main(rest)

    if sub == "runtime":
        from tools.cli.runtime import main as runtime_main
        return runtime_main(rest)

    if sub == "llm":
        if rest[:1] == ["doctor"]:
            from tools.llm.vllm_discovery import main as doctor_main
            return doctor_main(rest[1:])
        if rest[:1] == ["harnesses"]:
            from tools.llm.harness_llm_config import main as harnesses_main
            return harnesses_main(rest[1:])
        print("Usage: icdev llm doctor [--json] [--timeout SECONDS]\n"
              "       icdev llm harnesses [--llm auto|vllm|none] [--write] [--project DIR] [--json]",
              file=sys.stderr)
        return 2

    if sub == "demo":
        return _demo_main(rest)

    print(f"icdev: unknown subcommand '{sub}'\n\n{USAGE}", file=sys.stderr)
    return 2


def _demo_main(args: list[str]) -> int:
    """Handle 'icdev demo <cmd> [opts]'."""
    import argparse
    import json

    parser = argparse.ArgumentParser(prog="icdev demo")
    subs = parser.add_subparsers(dest="cmd")

    seed_p = subs.add_parser("seed", help="Provision a demo tenant with synthetic data")
    seed_p.add_argument("--tenant", required=True, help="Demo tenant slug (e.g. demo-acme)")
    seed_p.add_argument(
        "--canvases",
        default=None,
        help="Comma-separated canvas domains to seed (default: all 6 standard domains)",
    )

    parsed = parser.parse_args(args)
    if parsed.cmd == "seed":
        canvases = (
            [c.strip() for c in parsed.canvases.split(",") if c.strip()]
            if parsed.canvases
            else None
        )
        from icdev.tools.demo.seeder import seed_demo_tenant
        result = seed_demo_tenant(parsed.tenant, canvases=canvases)
        print(json.dumps(result, indent=2))
        return 0

    parser.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())
