# CUI // SP-CTI
"""Migration Canvas workflow steps -- the scripts the ``mdc`` Studio workflow runs.

Each module is a step a workflow invokes as ``python <path> --project-id P [--run-id R] --json`` and prints one
JSON object. They were ``tools/migration/`` (discovery, wave export, runbook export, validation) and
``tools/mdc/`` (readiness, IaC) until the migration consolidation (docs/features/migration-consolidation.md).
"""
