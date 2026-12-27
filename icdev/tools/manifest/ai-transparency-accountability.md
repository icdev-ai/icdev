# AI Transparency & Accountability (Phase 48-49)

> Shard of `tools/manifest.md`. See index at `tools/manifest.md`.

## AI Transparency & Accountability (Phase 48-49)
| Tool | File | Description | Input | Output |
|------|------|-------------|-------|--------|
| Accountability Manager | tools/compliance/accountability_manager.py | AI oversight plans, CAIO, appeals, ethics (D316-D321) | --summary, --register-oversight, --designate-caio, --json | Accountability records |
| AI Accountability Audit | tools/compliance/ai_accountability_audit.py | Cross-framework accountability audit (D316-D321) | --project-id, --json | Audit report |
| AI Impact Assessor | tools/compliance/ai_impact_assessor.py | Algorithmic impact assessment (D320) | --project-id, --ai-system, --json | Impact assessment |
| AI Incident Response | tools/compliance/ai_incident_response.py | AI incident logging and stats (D318) | --log, --stats, --project-id, --json | Incident records |
| AI Inventory Manager | tools/compliance/ai_inventory_manager.py | OMB M-25-21 AI system inventory (D312) | --register, --list, --export, --json | Inventory records |
| AI Reassessment Scheduler | tools/compliance/ai_reassessment_scheduler.py | Reassessment schedule manager (D316) | --create, --overdue, --json | Schedule records |
| AI Transparency Audit | tools/compliance/ai_transparency_audit.py | Cross-framework transparency audit (D307-D315) | --project-id, --json, --human | Audit report |
| Classification Resolver | tools/compliance/classification_resolver.py | Dynamic classification resolution per project | (library) | Classification level |
| Compliance Exporter [DEPRECATED] | tools/compliance/compliance_exporter.py | Multi-format compliance artifact export | --project-id, --format, --json | Exported artifacts |
| Fairness Assessor | tools/compliance/fairness_assessor.py | AI fairness compliance assessment (D311) | --project-id, --gate, --json | Fairness assessment |
| GAO AI Assessor | tools/compliance/gao_ai_assessor.py | GAO-21-519SP AI accountability assessment | --project-id, --json | Assessment results |
| GAO Evidence Builder | tools/compliance/gao_evidence_builder.py | GAO evidence collection from ICDEV™ data (D313) | --project-id, --json | Evidence bundle |
| Model Card Generator | tools/compliance/model_card_generator.py | Google-format model cards (D308) | --project-id, --model-name, --json | Model card |
| Narrative Generator | tools/compliance/narrative_generator.py | Compliance narrative workflow (F4) | --project-id, --batch, --pending, --json | Narrative drafts |

| AI Mission Metrics | tools/compliance/ai_mission_metrics.py | Per-use-case mission metrics and thresholds; pass/warn/fail/unknown verdicts (aia-fit-02) | --validate, --show --project-id --use-case, --json | Mission-metric verdicts |
| AI Evidence | tools/compliance/ai_evidence.py | Measures an AI use case against its mission metrics: runs its evals (eval_runner) and red team (llm_red_team), p95 latency from ai_telemetry; appends to the ai_mission_measurements ledger and files evals/red-team runs as expiring cato_evidence (SA-11 / CA-8) (aia-eval-01) | --project-id, --use-case, --record --metric --value, --json; latest_measurements(), measure_use_case() | Mission-metric evaluation + ledger rows |
| AI Pre-Deployment Gate | tools/compliance/ai_predeploy_gate.py | Evaluates the declared `ai_governance` / `ai_accountability` gate ids in `args/security_gates.yaml` per AI use case (aia-eval-03): a high-impact/safety-/rights-impacting use case with no current passing eval + red-team evidence (`predeployment_testing_missing_for_high_impact`), no named owner (`named_owner_missing_for_high_impact`), no CAIO, no oversight plan, no impact assessment, an open critical incident or a reassessment >90d overdue is BLOCKED; severity comes from the YAML lists, an unjudgeable blocking condition blocks, undecidable ids are listed `not_evaluable`. Enforced in the comply phase (`icdev_comply.py`, `deployment_gates.ai_predeploy_gate_blocked`) and a CI step. Time-boxed override by the owner or an ao/issm/isso/admin user with a reason, recorded in audit_trail (`ai.predeploy_gate_override`). | --gate [--project-id] [--use-case-id] [--db-path] [--json]; --override --use-case-id --actor --reason --days; evaluate_predeploy_gate(), record_override() | {verdict pass/blocked/nothing_to_gate, use_cases[{status, blocking[], warnings[], override}]}; exit 0 pass/nothing to gate, 1 blocked, 2 cannot run |
| AI Degradation Forecast | tools/compliance/ai_degradation_forecast.py | Forecasts each AI mission metric from the ai_mission_measurements ledger: least-squares trend + EWMA level, projected threshold-crossing date, confidence from point count and R2; status insufficient_data/stable/improving/declining/degrading/already_breached; degraded_forecast input to the fitness verdict (aia-mon-04) | --project-id, --use-case, --min-points, --window-days, --horizon-days, --json; forecast_use_case(), forecast_metric() | Per-metric forecast + degraded_forecast flag |
