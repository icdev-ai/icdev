-- CUI // SP-CTI
--
-- aia-eval-01: the measurement ledger for AI use-case mission metrics. One row per
-- metric per measurement, never updated: the latest row is the current value
-- (tools.compliance.ai_mission_metrics.evaluate), the series is what a degradation
-- forecast reads (aia-mon-04). cato_evidence cannot hold this -- it keeps one row per
-- (project, control, type, source) and overwrites it, with no value and no result.
CREATE TABLE IF NOT EXISTS ai_mission_measurements (
    id            TEXT PRIMARY KEY,
    project_id    TEXT NOT NULL,
    use_case      TEXT NOT NULL,
    metric_id     TEXT NOT NULL,
    kind          TEXT NOT NULL,
    value         REAL,
    verdict       TEXT,
    source        TEXT NOT NULL,
    report_path   TEXT,
    report_hash   TEXT,
    detail_json   TEXT,
    measured_at   TEXT NOT NULL,
    classification TEXT NOT NULL DEFAULT 'CUI'
);
CREATE INDEX IF NOT EXISTS idx_ai_mission_measurements_metric
    ON ai_mission_measurements(project_id, use_case, metric_id, measured_at);
