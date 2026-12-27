#!/usr/bin/env bash
# CUI // SP-CTI
# ICDEV™ Linux/macOS/container production launcher.
# Replaces Windows Task Scheduler for POSIX bare-metal and container PID 1.
#
# Usage:
#   ./scripts/start-production.sh [--no-ollama] [--dry-run]
#
# Container (docker-compose CMD override):
#   command: ["/app/scripts/start-production.sh"]
#
# Systemd (via scripts/icdev.service.template):
#   ExecStart=%h/icdev/scripts/start-production.sh

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

export PYTHONPATH="${PROJECT_ROOT}"
export PYTHONUNBUFFERED=1
export PYTHONDONTWRITEBYTECODE=1
export PYTHONIOENCODING=utf-8
export ICDEV_GENESIS_ENABLED="${ICDEV_GENESIS_ENABLED:-true}"

# Load .env if present and not already set by container runtime
if [ -f "${PROJECT_ROOT}/.env" ]; then
    set -a
    # shellcheck disable=SC1091
    source "${PROJECT_ROOT}/.env"
    set +a
fi

# Ensure runtime scratch directories exist (also created by Dockerfile, belt-and-suspenders)
mkdir -p "${PROJECT_ROOT}/.tmp/genesis"

cd "${PROJECT_ROOT}"

# svc-boot-01: the PROJECT interpreter, never a bare python3 -- on a PEP 668 host
# (Arch, Debian, Fedora) that is the system Python, which has none of ICDEV's
# packages. project_python.py resolves $VIRTUAL_ENV -> .venv -> the interpreter
# running it (in a container image, that is the image's python3).
PY="$(python3 tools/dx/project_python.py 2>/dev/null || command -v python3)"

echo "[icdev] Project root : ${PROJECT_ROOT}"
echo "[icdev] Python       : ${PY} ($("${PY}" --version 2>&1))"
echo "[icdev] Platform     : $(uname -s)"
echo "[icdev] Profile      : ${ICDEV_SERVICE_PROFILE:-<args/services.yaml default_profile>}"
echo "[icdev] Starting services..."

# Same preparation as `icdev service start` (stale PG backends, interrupted
# kanban tasks, schema). Best-effort: it never keeps ICDEV down.
"${PY}" -m tools.ops.service prepare || echo "[icdev] prepare reported a problem -- starting anyway"

exec "${PY}" -B tools/genesis/launch.py "$@"
