# CUI // SP-CTI
"""Canonical canvas compliance-posture aggregation (cnr-cc-02).

Single source of truth for the per-canvas compliance *scores* shown on the
dashboard home page (Compliance Posture widget) and available to the MCP /
summary surfaces. Previously this logic lived inline in
``tools/dashboard/app.py``'s index route AND was duplicated (against stale
per-canvas SQLite files) by ``canvas_aggregator.get_canvas_compliance_summary``.
Both now delegate here.

Backend-aware: each canvas is read through its own ``db/init_db.get_connection``
(honoring the canvas's STORAGE_BACKEND / PG_DATABASE env vars) with RLS disabled,
rather than opening the stale per-canvas ``.db`` file. This is the runtime
*posture* view (numeric scores + open/closed counts). It is complementary to,
not the same as, the two other canvas surfaces:

  * ``compliance.py::get_all_cards`` — per-canvas badge cards (POA&M counts, ISA
    expiry, MITRE coverage, …) rendered on **/canvas-compliance** (Canvas
    Posture page).
  * ``tools/canvas_health`` — file-existence QA rendered on **/health/canvases**
    (Canvas Health).

The per-canvas scoring rules here are intentionally NOT rewritten — they are the
exact rules the index route has always used, lifted verbatim into one place.
"""
from __future__ import annotations

import importlib
import json
from typing import Any

from tools.logging.icdev_logger import get_logger

logger = get_logger("icdev.canvas_compliance.posture")

# Map dashboard-facing canvas names to the canvas init_db module that exports a
# backend-aware get_connection(). This respects each canvas's own
# STORAGE_BACKEND / PG_DATABASE env vars so the dashboard reads from PostgreSQL
# when the canvas is configured for PG instead of the stale per-canvas SQLite file.
_CANVAS_MODULES = {
    "Security": "tools.security_canvas.db.init_db",
    "Network": "tools.network.db.init_db",
    "Pipeline": "tools.pipeline.db.init_db",
    "Infra": "tools.infra_canvas.db.init_db",
    "Data": "tools.data_canvas.db.init_db",
    "Boundary": "tools.boundary_canvas.db.init_db",
    "Observability": "tools.observability_canvas.db.init_db",
    "Agentic AI": "tools.agentic_ai_canvas.db.init_db",
    "AI/ML": "tools.aiml_canvas.db.init_db",
    "QDC": "tools.qdc_canvas.db.init_db",
    "Migration": "tools.migration_canvas.db.init_db",
}

#: Rows the Compliance Posture widget renders that are NOT canvases -- they are
#: appended below the canvas loop from other tables (GovLift STIG checks, ZIG
#: maturity, the AI-ify posture). Listed here so a coverage report can name
#: them as surface rows with no design/engine pair to re-run, rather than
#: silently leaving them off the roster (rmf-inert-03).
NON_CANVAS_ROWS = ("GovLift", "Zero Trust", "AI-ify")

#: ``assessment_type`` written by the scheduled canvas_reassess reflex. Spelled
#: ONCE, here, because both sides need it: the reflex WRITES it and this surface
#: READS it to tell a scheduled refresh from a review somebody actually did.
SCHEDULED_ASSESSMENT_TYPE = "scheduled_reassess"


def surface_rows() -> list[str]:
    """Every row name the posture widget can render, in render order.

    The canvases come from ``_CANVAS_MODULES`` (the loop below) and the rest
    from ``NON_CANVAS_ROWS``. This is THE list a refresher measures its
    coverage against -- a copy elsewhere would drift the moment a canvas is
    added here (rmf-inert-03).
    """
    return list(_CANVAS_MODULES) + list(NON_CANVAS_ROWS)


def _open_canvas_connection(canvas_name: str) -> Any | None:
    """Open a backend-aware canvas connection with RLS disabled."""
    mod_name = _CANVAS_MODULES.get(canvas_name)
    if not mod_name:
        return None
    try:
        mod = importlib.import_module(mod_name)
        cconn = mod.get_connection()
        try:
            cconn.set_security_context(None)  # rls-bypass: canvas tables lack tenant_id/classification; module-level canvas connection disables RLS
        except Exception:
            pass
        return cconn
    except Exception:
        return None


def _score_or_none(cc, table: str, score_col: str = "score"):
    """Latest-per-design average, or None when the table holds NO evidence.

    Every caller used to be ``round(_latest_per_design_avg(...), 1)``, and that
    helper coerces a NULL average to ``0.0`` — so an empty table produced a
    confident score rather than an absence. For most canvases the number was
    ``0.0`` (which at least renders as "No data"); for Security it is
    ``100 - avg(risk)`` and an empty table scored a PERFECT 100.

    Asking for the row count first is what separates "assessed, and the average
    is zero" from "nothing has ever been assessed" (rem-hyg-09).
    """
    if not _has_rows(cc, table):
        return None
    return round(_latest_per_design_avg(cc, table, score_col), 1)


def _latest_per_design_avg(cc, table: str, score_col: str = "score") -> float:
    q = (
        f"SELECT AVG({score_col}) FROM {table} a1 "  # nosec B608
        f"WHERE created_at = ("
        f"  SELECT MAX(created_at) FROM {table} a2 "  # nosec B608
        f"  WHERE a2.design_id = a1.design_id"
        f")"
    )
    try:
        r = cc.execute(q).fetchone()
        return float(r[0] or 0)
    except Exception:
        fallback = cc.execute(f"SELECT AVG({score_col}) FROM {table}").fetchone()  # nosec B608
        return float(fallback[0] or 0)


#: Where each canvas's newest evidence timestamp lives. Used ONLY to report
#: staleness — never to compute a score. A canvas absent from this map reports
#: ``last_assessed: None``, which the surface renders as "unknown", not "fresh".
_ASSESSED_AT = {
    "Security":      ("sc_assessments", "ran_at"),
    # `ran_at`, not `created_at`: neither checks table has ever carried a
    # created_at column (DDL and the live PG catalogue agree, measured
    # 2026-09-07), so the old spelling raised, `_max_ts` swallowed it, and
    # Network/Pipeline rendered a score with NO age at all -- which on this
    # widget reads as fresh (rmf-inert-03).
    "Network":       ("nc_compliance_checks", "ran_at"),
    "Pipeline":      ("pc_compliance_checks", "ran_at"),
    "Infra":         ("idc_assessments", "created_at"),
    "Data":          ("dd_assessments", "created_at"),
    "Boundary":      ("bd_assessments", "created_at"),
    "Observability": ("od_assessments", "created_at"),
    "Agentic AI":    ("aadc_assessments", "created_at"),
    "AI/ML":         ("aiml_assessments", "created_at"),
    "QDC":           ("qdc_assessments", "created_at"),
    "Migration":     ("mc_assessments", "created_at"),
}


def _has_rows(cc, table: str) -> bool:
    """Does this table hold ANY evidence? Fail-closed to False.

    A score derived from SUMs of an empty table is arithmetic on nothing —
    ``100 - 0 - 0 - 0`` is 100 — so the row count has to be asked separately.
    An unreadable table is not evidence either, hence False on error.
    """
    try:
        r = cc.execute(f"SELECT COUNT(*) AS c FROM {table}").fetchone()  # nosec B608
        return int((r["c"] if isinstance(r, dict) else r[0]) or 0) > 0
    except Exception:
        # On PostgreSQL a failed statement ABORTS the transaction, and every
        # later read on the connection fails until it is rolled back -- so a
        # probe of an absent table (the scan corpus, rmf-rail-02) would have
        # blanked the timestamp read after it. Nothing here writes, so there
        # is nothing to lose. MEASURED 2026-09-07: last_assessed went null.
        try:
            cc.rollback()
        except Exception:
            pass
        return False


def _has_measured_zt_verdict(cc, table: str) -> bool:
    """Does the ZT device-scan corpus hold at least one MEASURED verdict?

    A ``pass`` or ``fail`` -- never ``unknown``. ``_has_rows`` alone answers
    "did the scanner run", not "did anything measure a device": rmf-zt-01's
    scanner records every unprobed check as ``unknown``, and no caller in the
    tree supplies a probe today, so a table can hold rows while having
    measured NOTHING (rmf-rail-03). ``verdict`` may be absent on a canvas DB
    predating the column (added in place by the scanner's own migration) --
    absence reads as unmeasured, not as an error. Fail-closed to False on any
    other error too, same as ``_has_rows``.
    """
    try:
        r = cc.execute(
            f"SELECT COUNT(*) AS c FROM {table} WHERE verdict IN ('pass', 'fail')"  # nosec B608
        ).fetchone()
        return int((r["c"] if isinstance(r, dict) else r[0]) or 0) > 0
    except Exception:
        try:
            cc.rollback()
        except Exception:
            pass
        return False


#: The PROBE corpus a Zero Trust posture number has to stand on (rmf-rail-02).
#: ``zig_maturity_scores`` is a reduction over DECLARED implementation statuses
#: (zig_capabilities / zig_activities, plus the ZTA bridge); the estate itself
#: is only ever observed through the device-compliance scanner, which writes
#: this table. Created lazily by the scanner, so on a deployment where it has
#: never run the table does not EXIST -- which `_has_rows` reads as False.
_ZT_SCAN_CORPUS = "zig_device_compliance_scans"

#: Where the Security canvas's assessments record what they FOUND.
_SECURITY_FINDINGS_LATEST = (
    "SELECT findings_json FROM sc_assessments a1 "
    "WHERE ran_at = (SELECT MAX(ran_at) FROM sc_assessments a2 "
    "WHERE a2.design_id = a1.design_id)"
)
_SECURITY_FINDINGS_ALL = "SELECT findings_json FROM sc_assessments"


def _security_findings(cc):
    """How many findings the LATEST assessment per design recorded, or None.

    ``open_findings`` on the Security row used to be ``COUNT(*) FROM
    sc_assessments`` -- the number of assessment ROWS wearing the name of a
    findings count -- so the row read "100.0 with 24 open findings" on a board
    holding 24 assessments (rmf-rail-02). The findings an assessment made are
    on its own ``findings_json``; counted here in Python, never with
    SQLite-dialect JSON SQL. None means the column could not be read or
    parsed, which is NOT zero findings, and the score rule treats it as such.
    """
    for query in (_SECURITY_FINDINGS_LATEST, _SECURITY_FINDINGS_ALL):
        try:
            rows = cc.execute(query).fetchall()
        except Exception:
            continue
        total = 0
        for row in rows:
            raw = row["findings_json"] if isinstance(row, dict) else row[0]
            try:
                parsed = json.loads(raw) if isinstance(raw, str) else (raw or [])
            except (TypeError, ValueError):
                return None
            if not isinstance(parsed, list):
                return None
            total += len(parsed)
        return total
    return None


#: Every sc_assessments row, oldest first, for the latest-per-design pick.
_SECURITY_SCORE_ROWS = (
    "SELECT design_id, assessment_type, risk_score, posture_grade, ran_at "
    "FROM sc_assessments ORDER BY ran_at"
)

#: Writers that store a PENALTY in ``risk_score`` (higher is WORSE): the
#: cross-canvas scans in tools/security_canvas/agent.py, graded F at >= 20/30.
#: Every other writer is the STRIDE engine (``run_security_assessment``), whose
#: ``risk_score`` is ``100 - penalty`` and graded A at >= 90.
_SECURITY_PENALTY_TYPES = frozenset(
    {"pipeline_scan", "idc_gap_scan", "ddc_cui_scan", "bdc_boundary_scan"})


def _security_row_score(assessment_type, risk_score, grade):
    """One sc_assessments row as a 0-100 higher-is-better score, or None.

    ``risk_score`` carries two semantics (see ``_SECURITY_PENALTY_TYPES``), so
    it is read per WRITER rather than averaged raw. MEASURED on the live board
    2026-09-17: all 24 rows are ``auto_stride`` engine rows at 0.0, grade F,
    and ``100 - avg(risk_score)`` rendered those 13 designs as a perfect 100 --
    while the Security canvas's own posture page, which reads the column as
    the engine writes it, shows grade F. None for a row that measured nothing:
    no number, or ``auto_remediator_verify``'s placeholder (0.0, grade N/A).
    """
    if risk_score is None or grade == "N/A":
        return None
    value = float(risk_score)
    if assessment_type in _SECURITY_PENALTY_TYPES:
        value = 100.0 - value
    return max(0.0, min(100.0, value))


def _security_avg_score(rows):
    """Mean of each design's LATEST scorable row, or None when none scores."""
    latest = {}
    for row in rows:
        d = dict(row) if hasattr(row, "keys") else dict(zip(
            ("design_id", "assessment_type", "risk_score", "posture_grade", "ran_at"), row))
        value = _security_row_score(d["assessment_type"], d["risk_score"], d["posture_grade"])
        if value is not None:
            latest[d["design_id"]] = value  # rows arrive oldest first
    if not latest:
        return None
    return round(sum(latest.values()) / len(latest), 1)


def _security_score(avg_score, open_findings):
    """``(score, score_basis)`` for the Security row.

    ``unmeasured``  no scorable assessment row at all (rem-hyg-09).
    ``contested``   a PERFECT 100.0 while the assessments carry open findings,
                    or the findings could not be read, which is not "none"
                    (rmf-rail-02). A reader cannot hold both numbers.
    ``measured``    otherwise. A measured 0.0 is a real answer and stays --
                    thirteen grade-F designs ARE a Security posture of 0.0.
    """
    if avg_score is None:
        return None, "unmeasured"
    score = round(float(avg_score), 1)
    if score >= 100.0 and (open_findings is None or open_findings > 0):
        return None, "contested"
    return score, "measured"


def _zero_trust_score(declared, corpus_has_rows: bool, corpus_has_measured: bool = True):
    """``(score, score_basis)`` for the Zero Trust row.

    ``declared`` is the maturity number the zig_* tables would produce --
    a reduction over DECLARED implementation statuses, or None when no zig row
    of any kind exists. It becomes a posture SCORE only over a device-scan
    corpus that holds rows. MEASURED on the live board 2026-09-07: the
    latest-per-pillar slice of zig_maturity_scores is EXACTLY 1.0 for all seven
    pillars (one run, 2026-06-27 19:44:59 -- seven independent pillars landing
    on a perfect score at once is a seeded run), while
    ``zig_device_compliance_scans`` does not exist on the backend and the
    device posture reads ``not_evaluated``. rmf-zt-01 already states the
    reading: EXPECT ``unmeasured`` until a probe source is wired. The declared
    number is carried on the row, labelled, so it is reported and never scored.

    ``corpus_has_rows`` alone is not enough (rmf-rail-03): the scanner records
    every unprobed check as ``unknown``, and today NOTHING in the tree supplies
    it a probe (the Falcon adapter is a stub, rmf-zt-01), so ``run_fleet_scan``
    against real hostnames fills the table with rows that measured nothing at
    all. That corpus reads ``_has_rows`` True the instant it exists -- so an
    ordinary scanner run would have turned "Not assessed" straight into the
    declared 100.0, measured over checks that measured nothing. A corpus that
    holds rows but not one ``pass``/``fail`` verdict among them is therefore
    its own distinct unmeasured reason, not the same one as no corpus at all.
    """
    if declared is None:
        return None, "unmeasured:no_maturity_rows"
    if not corpus_has_rows:
        return None, "unmeasured:no_device_scan_corpus"
    if not corpus_has_measured:
        return None, "unmeasured:no_measured_device_checks"
    return declared, "measured"


def _max_ts(cc, table: str, col: str):
    """Newest value of a timestamp column, or None. Never raises."""
    try:
        r = cc.execute(f"SELECT MAX({col}) AS m FROM {table}").fetchone()  # nosec B608
        value = r["m"] if isinstance(r, dict) else r[0]
        return str(value) if value else None
    except Exception:
        return None


def _last_assessed(cc, canvas_name: str):
    """Newest evidence timestamp as an ISO string, or None if there is none.

    Reported so the surface can render an AGE. Measured on the live board
    2026-08-20, every canvas was between 33 and 71 days stale and the widget
    said nothing at all — a score from June was indistinguishable from one taken
    that morning. None means "no evidence / could not read", which a renderer
    must show as unknown rather than as fresh.
    """
    spec = _ASSESSED_AT.get(canvas_name)
    if not spec:
        return None
    return _max_ts(cc, *spec)


#: Which assessment tables carry a column that says WHO wrote the row. A canvas
#: absent here cannot tell a scheduled refresh from a review, and reports that
#: as ``None`` -- never as either answer. nc/pc_compliance_checks carry a
#: `check_type` (what was checked, not who), aadc_assessments nothing, and
#: aiml_assessments a `framework_id`; none of those is a writer label.
_ASSESSMENT_TYPE_COL = {
    "Security":      "assessment_type",
    "Infra":         "assessment_type",
    "Data":          "assessment_type",
    "Boundary":      "assessment_type",
    "Observability": "assessment_type",
    "QDC":           "assessment_type",
    "Migration":     "assessment_type",
}


def _last_assessed_detail(cc, canvas_name: str) -> dict:
    """``last_assessed`` plus WHO wrote it and when a non-scheduled row last did.

    Three keys, and the last two exist because widening the scheduled refresher
    (rmf-inert-03) makes ``last_assessed`` CURRENT for a canvas whose estate
    nobody has looked at since June: a scheduled re-derivation over the same
    inputs is a newer timestamp on the same evidence. So:

      last_assessed         newest evidence of ANY kind (unchanged meaning)
      last_assessed_source  ``scheduled`` if the newest row was written by the
                            canvas_reassess reflex, ``canvas`` if by anything
                            else (a click in the canvas UI, its own
                            auto-assess), None when the table cannot say
      last_reviewed         newest row NOT written by the scheduled reflex;
                            None when there is none or the table cannot say

    ``None`` is never filled in from ``last_assessed``: a table with no writer
    column would then report every scheduled refresh as a review.
    """
    out = {"last_assessed": _last_assessed(cc, canvas_name),
           "last_assessed_source": None, "last_reviewed": None}
    spec = _ASSESSED_AT.get(canvas_name)
    type_col = _ASSESSMENT_TYPE_COL.get(canvas_name)
    if not spec or not type_col or out["last_assessed"] is None:
        return out
    table, tcol = spec
    try:
        r = cc.execute(
            f"SELECT {type_col} AS t FROM {table} "                    # nosec B608
            f"WHERE {tcol} = (SELECT MAX({tcol}) FROM {table}) LIMIT 1"  # nosec B608
        ).fetchone()
        newest_type = (r["t"] if isinstance(r, dict) else r[0]) if r else None
        if newest_type is not None:
            out["last_assessed_source"] = (
                "scheduled" if str(newest_type) == SCHEDULED_ASSESSMENT_TYPE else "canvas")
        r2 = cc.execute(
            f"SELECT MAX({tcol}) AS m FROM {table} "                   # nosec B608
            f"WHERE {type_col} IS NULL OR {type_col} != %s",           # nosec B608
            (SCHEDULED_ASSESSMENT_TYPE,),
        ).fetchone()
        value = (r2["m"] if isinstance(r2, dict) else r2[0]) if r2 else None
        out["last_reviewed"] = str(value) if value else None
    except Exception:
        try:
            cc.rollback()
        except Exception:
            pass
    return out


def daily_trend(scores) -> tuple[str, Any]:
    """30-day direction from a list of ``{"score", "date"}`` — like with like.

    This used to be ``scores[0] - scores[-1]`` over rows ordered by timestamp
    across ALL designs, so a canvas holding one row per design (Boundary: 6
    rows, 6 designs) had design F's score subtracted from design A's and the
    difference reported as a trend. That is design-mix noise, and it produces a
    confident red ▼ from data that never moved.

    Averaging per DAY first makes both ends the same kind of quantity: the mean
    across whatever designs were assessed that day.

    Returns ``("unmeasured", None)`` when fewer than two DAYS are present.
    ``flat`` claims a measurement held steady; with one point there was no
    measurement, and on this board that is the state of every canvas — none has
    been assessed inside the window at all. The two must not render alike.
    """
    by_day: dict = {}
    for s in scores or []:
        by_day.setdefault(str(s["date"]), []).append(s["score"])
    days = sorted(by_day)
    if len(days) < 2:
        return "unmeasured", None
    newest = sum(by_day[days[-1]]) / len(by_day[days[-1]])
    oldest = sum(by_day[days[0]]) / len(by_day[days[0]])
    delta = round(newest - oldest, 1)
    if delta >= 2.0:
        return "up", delta
    if delta <= -2.0:
        return "down", delta
    return "flat", delta


def compute_canvas_posture(conn) -> tuple[list[dict], float]:
    """Return ``(canvas_compliance, overall_score)`` across all canvases.

    ``conn`` is the main ICDEV database connection (used for GovLift STIG checks,
    which live in icdev.db rather than a canvas DB). Each canvas is otherwise read
    through its own backend-aware connection.

    Each ``canvas_compliance`` row::

        {"name": str, "score": float | None, "score_basis": str,
         "open_findings": int, "closed_findings": int, "last_assessed": str | None}

    ``score`` is None -- never a number -- when nothing was measured, and
    ``score_basis`` says why (``unmeasured``, ``contested``, ...). The overall
    is the mean of every MEASURED score, a measured 0.0 included, and is None
    when nothing was measured (rmf-rail-02).
    """
    canvas_compliance: list[dict] = []
    overall_scores: list[float] = []

    for canvas_name in _CANVAS_MODULES:
        cconn = _open_canvas_connection(canvas_name)
        if not cconn:
            continue
        basis = None
        try:
            if canvas_name == "Security":
                # Each design's latest SCORABLE assessment, put on one
                # higher-is-better scale in Python (_security_row_score) --
                # never `100 - AVG(risk_score)`, which inverted every engine row.
                avg_score = _security_avg_score(cconn.execute(_SECURITY_SCORE_ROWS).fetchall())
                # The findings the latest assessments RECORDED, off their own
                # findings_json -- never the assessment row count wearing that
                # name (rmf-rail-02). None means unreadable, not zero.
                findings = _security_findings(cconn)
                # NOT ASSESSED, never 100.0 (rem-hyg-09): no scorable row is
                # no score. And never a perfect score BESIDE open findings
                # (rmf-rail-02): that composite is `contested`.
                score, basis = _security_score(avg_score, findings)
                open_f = findings
                closed_f = 0
            elif canvas_name in ("Network", "Pipeline"):
                checks_tbl = "nc_compliance_checks" if canvas_name == "Network" else "pc_compliance_checks"
                findings_tbl = "nc_compliance_findings" if canvas_name == "Network" else "pc_compliance_findings"
                try:
                    r = cconn.execute(
                        f"SELECT SUM(passed) as p, SUM(failed) as f FROM {checks_tbl}"  # nosec B608
                    ).fetchone()
                    passed_c = int(r["p"] or 0)
                    failed_c = int(r["f"] or 0)
                    total_c = passed_c + failed_c
                    if total_c == 0:
                        raise ValueError("no checks")
                    score = round(passed_c / total_c * 100, 1)
                    open_f = failed_c
                    closed_f = passed_c
                except Exception:
                    open_f = cconn.execute(
                        f"SELECT COUNT(*) as cnt FROM {findings_tbl} WHERE status = 'open'"  # nosec B608
                    ).fetchone()["cnt"]
                    closed_f = cconn.execute(
                        f"SELECT COUNT(*) as cnt FROM {findings_tbl} WHERE status != 'open'"  # nosec B608
                    ).fetchone()["cnt"]
                    total_f = open_f + closed_f
                    # NOT ASSESSED, never 100.0 (rem-hyg-09). This branch is
                    # reached when the checks table is empty, and the old
                    # `else 100.0` then rendered a canvas nobody had ever
                    # assessed as a full green bar at perfect compliance.
                    # Measured on the live board: nc_compliance_checks and
                    # pc_compliance_checks both held ZERO rows and both scored
                    # 100.0, inflating the headline from 87.9 to 90.7.
                    score = round(closed_f / total_f * 100, 1) if total_f > 0 else None
            elif canvas_name in ("Infra", "Data"):
                tbl = "idc_assessments" if canvas_name == "Infra" else "dd_assessments"
                score = _score_or_none(cconn, tbl)
                open_f = 0
                closed_f = 0
            elif canvas_name == "Boundary":
                try:
                    score = _score_or_none(cconn, "bd_assessments")
                    cat_row = cconn.execute(
                        "SELECT SUM(cat1_findings) as c1, SUM(cat2_findings) as c2, "
                        "SUM(cat3_findings) as c3 FROM bd_assessments a1 "
                        "WHERE created_at = (SELECT MAX(created_at) FROM bd_assessments a2 "
                        "WHERE a2.design_id = a1.design_id)"
                    ).fetchone()
                    open_f = int((cat_row["c1"] or 0) + (cat_row["c2"] or 0) + (cat_row["c3"] or 0))
                except Exception:
                    row = cconn.execute(
                        "SELECT SUM(cat1_findings) as cat1, SUM(cat2_findings) as cat2, "
                        "SUM(cat3_findings) as cat3, AVG(score) as avg_score FROM bd_assessments"
                    ).fetchone()
                    score = round(float(row["avg_score"] or 0), 1)
                    open_f = int((row["cat1"] or 0) + (row["cat2"] or 0) + (row["cat3"] or 0))
                closed_f = 0
            elif canvas_name == "Observability":
                score = _score_or_none(cconn, "od_assessments")
                open_f = 0
                closed_f = 0
            elif canvas_name == "Agentic AI":
                score = _score_or_none(cconn, "aadc_assessments")
                open_f = 0
                closed_f = 0
            elif canvas_name == "AI/ML":
                score = _score_or_none(cconn, "aiml_assessments")
                open_f = 0
                closed_f = 0
            elif canvas_name == "QDC":
                score = _score_or_none(cconn, "qdc_assessments")
                open_f = 0
                closed_f = 0
            elif canvas_name == "Migration":
                # Score what the canvas WRITES (rmf-rail-03). This used to SUM
                # cat1/2/3_findings gated on `assessment_type = 'validation'`
                # while gating PRESENCE on `_has_rows(mc_assessments)` -- ANY
                # row, of ANY type. The Assess button (mc_api_assess) writes
                # 'full' and governance writes 'governance'; only
                # tools/migration_canvas/workflow/validation.py writes 'validation'. So the
                # ordinary path -- create a design, press Assess -- passed
                # `_has_rows`, found zero 'validation' rows to SUM, and
                # `100 - 0*20 - 0*10 - 0*5` read 100.0 beside whatever grade
                # the Assess button actually recorded. Every mc_assessments
                # row (whatever its assessment_type) already carries its OWN
                # `score`/`grade` on the same 0-100 scale (mc_api_assess,
                # mdc_api_governance, validator.py all compute and store it),
                # exactly like every other canvas's `_score_or_none` -- so
                # read that column instead of re-deriving one from a
                # type-filtered SUM.
                score = _score_or_none(cconn, "mc_assessments")
                try:
                    cat_row = cconn.execute(
                        "SELECT SUM(cat1_findings) as c1, SUM(cat2_findings) as c2, "
                        "SUM(cat3_findings) as c3 FROM mc_assessments a1 "
                        "WHERE created_at = (SELECT MAX(created_at) FROM mc_assessments a2 "
                        "WHERE a2.design_id = a1.design_id)"
                    ).fetchone()
                    open_f = int((cat_row["c1"] or 0) + (cat_row["c2"] or 0) + (cat_row["c3"] or 0))
                except Exception:
                    row = cconn.execute(
                        "SELECT SUM(cat1_findings) as cat1, SUM(cat2_findings) as cat2, "
                        "SUM(cat3_findings) as cat3 FROM mc_assessments"
                    ).fetchone()
                    open_f = int((row["cat1"] or 0) + (row["cat2"] or 0) + (row["cat3"] or 0))
                closed_f = 0
            else:
                continue

            canvas_compliance.append(
                {
                    "name": canvas_name,
                    "score": score,
                    # WHY the score is what it is. `measured` | `unmeasured` |
                    # `contested` (Security). A None score always has a reason
                    # beside it, so "not assessed" is never a shrug.
                    "score_basis": basis or ("measured" if score is not None else "unmeasured"),
                    "open_findings": open_f,
                    "closed_findings": closed_f,
                    # When the newest evidence was written, or None if there is
                    # none. Rendered as an age so a two-month-old score cannot
                    # look like one taken this morning (rem-hyg-09) -- and who
                    # wrote it, so a scheduled refresh cannot pass for a review
                    # (rmf-inert-03).
                    **_last_assessed_detail(cconn, canvas_name),
                }
            )
            # `score is None` means NOT ASSESSED and must never be averaged. A
            # MEASURED 0.0 is a real answer and enters the denominator: the
            # old `score > 0` gate dropped it, so the headline read HIGHER
            # because a canvas scored zero (rmf-rail-02). Compare against None
            # explicitly, never for truthiness.
            if score is not None:
                overall_scores.append(score)
        except Exception:
            pass  # Graceful if canvas has no data / table missing
        finally:
            try:
                cconn.close()
            except Exception:
                pass

    # GovLift STIG checks (stored in main icdev.db, not a canvas DB)
    try:
        stig_row = conn.execute(
            "SELECT "
            "SUM(CASE WHEN status IN ('not_a_finding','not_applicable') THEN 1 ELSE 0 END) as passed, "
            "SUM(CASE WHEN status = 'open' THEN 1 ELSE 0 END) as open_cnt, "
            "COUNT(*) as total FROM govlift_stig_checks"
        ).fetchone()
        stig_total = int(stig_row["total"] or 0)
        if stig_total > 0:
            stig_passed = int(stig_row["passed"] or 0)
            stig_open = int(stig_row["open_cnt"] or 0)
            stig_score = round(stig_passed / stig_total * 100, 1)
            canvas_compliance.append({
                "name": "GovLift",
                "score": stig_score,
                "score_basis": "measured",
                "open_findings": stig_open,
                "closed_findings": stig_passed,
                # These two rows are appended outside the canvas loop, so they
                # need the field explicitly or they would be the only rows
                # without one — and a MISSING key renders differently from a
                # known-absent timestamp (rem-hyg-09).
                "last_assessed": _max_ts(conn, "govlift_stig_checks", "checked_at"),
                # No scheduled writer exists for these rows, and the table has
                # no writer column, so the source is unknown -- never "canvas".
                "last_assessed_source": None,
                "last_reviewed": None,
            })
            # A measured 0.0 (every check open) is a real answer (rmf-rail-02).
            overall_scores.append(stig_score)
    except Exception:
        pass  # GovLift tables may not be initialized yet

    # ZIG Zero Trust maturity (security_canvas backend — zig_* tables).
    # The maturity number is a reduction over DECLARED statuses; it is a
    # posture SCORE only over a device-scan corpus that holds rows
    # (rmf-rail-02 -- see _zero_trust_score).
    try:
        zconn = _open_canvas_connection("Security")
        if zconn:
            try:
                declared_rows = (
                    _has_rows(zconn, "zig_maturity_scores")
                    or _has_rows(zconn, "zig_capabilities")
                    or _has_rows(zconn, "zig_activities")
                )
                r = zconn.execute(
                    "SELECT AVG(score) FROM zig_maturity_scores m1 "
                    "WHERE assessment_run_at = ("
                    "  SELECT MAX(assessment_run_at) FROM zig_maturity_scores m2 "
                    "  WHERE m2.pillar_slug = m1.pillar_slug)"
                ).fetchone()
                zig_raw = float(r[0] or 0)
                if zig_raw == 0:
                    cap_r = zconn.execute(
                        "SELECT COUNT(*) as total, "
                        "SUM(CASE WHEN implementation_status='implemented' THEN 1.0 "
                        "    WHEN implementation_status='in_progress' THEN 0.5 ELSE 0.0 END) as impl "
                        "FROM zig_capabilities"
                    ).fetchone()
                    cap_total = float(cap_r["total"] or 0)
                    cap_rate = (float(cap_r["impl"] or 0) / cap_total) if cap_total > 0 else 0.0
                    act_r = zconn.execute(
                        "SELECT COUNT(za.id) as total, "
                        "SUM(CASE WHEN zac.status='complete' THEN 1.0 "
                        "    WHEN zac.status='in_progress' THEN 0.5 ELSE 0.0 END) as comp "
                        "FROM zig_activities za "
                        "LEFT JOIN zig_activity_completions zac ON zac.activity_id = za.id"
                    ).fetchone()
                    act_total = float(act_r["total"] or 0)
                    act_rate = (float(act_r["comp"] or 0) / act_total) if act_total > 0 else 0.0
                    zig_raw = 0.6 * act_rate + 0.4 * cap_rate
                # The DECLARED maturity: None when no zig row of any kind
                # exists -- the old `float(r[0] or 0)` coerced that to 0.0.
                declared = round(zig_raw * 100, 1) if declared_rows else None
                # Read the timestamp BEFORE probing a table that may not exist.
                zig_last = _max_ts(zconn, "zig_maturity_scores", "assessment_run_at")
                zt_corpus_has_rows = _has_rows(zconn, _ZT_SCAN_CORPUS)
                # Only probe for a MEASURED verdict once rows exist -- same
                # short-circuit rmf-rail-02 already relies on for the scan
                # corpus itself, and it skips a query against a table that may
                # not exist at all.
                zt_corpus_has_measured = (
                    zt_corpus_has_rows and _has_measured_zt_verdict(zconn, _ZT_SCAN_CORPUS)
                )
                zig_score, zig_basis = _zero_trust_score(
                    declared, zt_corpus_has_rows, zt_corpus_has_measured)
                canvas_compliance.append({
                    "name": "Zero Trust",
                    "score": zig_score,
                    "score_basis": zig_basis,
                    # Reported, labelled, never scored: what the zig_* tables
                    # DECLARE, so an operator can still see the seeded 100.0
                    # beside the reason it is not a posture.
                    "declared_maturity": declared,
                    "open_findings": 0,
                    "closed_findings": 0,
                    # `zig_last` is main's same _max_ts read, hoisted by rmf-rail-02 so
                    # the timestamp is taken BEFORE probing a table that may not exist.
                    # main's two new fields ride along unchanged.
                    "last_assessed": zig_last,
                    "last_assessed_source": None,
                    "last_reviewed": None,
                })
                # A MEASURED 0.0 -- rmf-zt-01's fail-closed verdict for an
                # unverifiable posture -- stays in the denominator (rmf-rail-02).
                if zig_score is not None:
                    overall_scores.append(zig_score)
            finally:
                zconn.close()
    except Exception:
        pass  # ZIG tables may not be initialized yet

    # AI-ify compliance posture (deterministic AI-governance grade —
    # the same score shown on /ai-ify/posture and the /compliance hub).
    # Uses the backend-aware canvas connection (PG or SQLite), NOT the
    # stale SQLite file, and the posture engine, NOT opportunity value.
    try:
        from tools.aiify.posture import compute_posture as _aiify_cp
        from tools.aiify.db.init_db import get_connection as _aiify_cn
        _ac = _aiify_cn()
        try:
            _ac.set_security_context(None)  # rls-bypass: aiify canvas tables lack tenant_id/classification; use canvas connection with RLS disabled
        except Exception:
            pass
        try:
            _ap = _aiify_cp(_ac)
        finally:
            _ac.close()
        if _ap.get("counts", {}).get("total_scans", 0) > 0:
            aiify_score = _ap.get("overall_score", 0.0)
            _weak = [d for d in _ap.get("dimensions", [])
                     if d.get("score") is not None and d["score"] < 80]
            canvas_compliance.append({
                "name": "AI-ify",
                "score": aiify_score,
                "score_basis": "measured" if aiify_score is not None else "unmeasured",
                "open_findings": len(_weak),
                "closed_findings": 0,
            })
            if aiify_score is not None:
                overall_scores.append(aiify_score)
    except Exception:
        pass  # AI-ify tables may not be initialized yet

    # None, never 0.0, over an empty denominator: a board where nothing was
    # measured has no overall (rmf-rail-02; the rem-hyg-13 rule).
    overall_score = round(sum(overall_scores) / len(overall_scores), 1) if overall_scores else None
    return canvas_compliance, overall_score
