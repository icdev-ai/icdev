import sys
from pathlib import Path

# kax-conflict-05: run by path, sys.path[0] is this file's own directory — never
# the import root. Bootstrap it before the first first-party import below.
# parents[N] is whatever holds this file's `tools` package: the repo root in
# tools/, and <repo>/icdev in the icdev/ mirror (which is what a wheel ships).
_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))
_ICDEV_ROOT = _REPO_ROOT if (_REPO_ROOT / "icdev").is_dir() else _REPO_ROOT.parent
if str(_ICDEV_ROOT) not in sys.path:
    sys.path.insert(0, str(_ICDEV_ROOT))

# Backward-compat shim — canonical module is icdev/tools/testing/qa_agent_runner.py
from icdev.tools.testing.qa_agent_runner import (  # noqa: F401
    STATUS_FAILED,
    STATUS_INCOMPLETE,
    STATUS_NO_TESTS,
    STATUS_PASSED,
    TestFailure,
    QARunResult,
    batch_specs,
    build_playwright_cmd,
    build_playwright_env,
    ENV_REUSED_SERVER,
    count_screenshot_attachments,
    derive_status,
    discover_coverage_gaps,
    generate_spec_stub,
    resolve_spec_files,
    run_e2e_suite,
    parse_playwright_json,
    file_failure_tasks,
    record_run,
    record_failure,
    get_run_status,
    write_run_report,
    main,
    # qa-fail-5cacee65f1d03c8c: host-stall sampling beside every batch
    SAMPLE_HEALTH_SLOW,
    SAMPLE_HOST_STALLED,
    SAMPLE_OK,
    SAMPLE_UNREACHABLE,
    STALL_KINDS,
    StallSample,
    StallSampler,
    annotate_failures_with_stalls,
    classify_sample,
    failure_during_stall,
    probe_health,
    resolve_e2e_base_url,
    server_unreachable_evidence,
    summarize_stalls,
    wait_for_server_exit,
)

if __name__ == "__main__":
    import sys
    sys.exit(main())
