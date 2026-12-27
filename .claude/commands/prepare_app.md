# Prepare Application — Pre-Test/Review Setup

Setup the ICDEV™ environment for E2E tests or review validation.

Every step is `icdev service` (tools/ops/service.py), so the same preparation runs
with no Claude Code present: `python -m tools.ops.service start --profile dashboard`.

## Variables

DASHBOARD_PORT: 5050

## Setup Steps

1. **Resolve the project interpreter** (every step below uses it):
   ```bash
   PY="$(python3 tools/dx/project_python.py 2>/dev/null || python tools/dx/project_python.py)"
   ```

2. **Prepare and start the dashboard** — schema init (idempotent), stale-lock cleanup,
   then the supervisor with the dashboard only. Already running → nothing restarts:
   ```bash
   PY="$(python3 tools/dx/project_python.py 2>/dev/null || python tools/dx/project_python.py)"
   "$PY" -m tools.ops.service start --profile dashboard
   ```
   For SaaS/portal tests use `--profile production` instead: it also initialises the
   platform database and starts the portal.

3. **Verify dashboard is healthy**:
   ```bash
   PY="$(python3 tools/dx/project_python.py 2>/dev/null || python tools/dx/project_python.py)"
   sleep 3
   "$PY" -m tools.ops.service status
   "$PY" -c "import urllib.request; r = urllib.request.urlopen('http://localhost:5050/health', timeout=5); print(r.read().decode())" 2>/dev/null || echo "WARNING: Dashboard health check failed"
   ```

## Notes

- Dashboard runs on 127.0.0.1:5050; its log is `.tmp/dashboard.log`, the supervisor's `.tmp/genesis/launcher.log`
- DB files are created in `data/` directory
- To stop: `"$PY" -m tools.ops.service stop`
- All setup is idempotent — safe to run multiple times
