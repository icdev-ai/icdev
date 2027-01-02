# CUI // SP-CTI
"""tokopt-llm-04: waste that is not reported is not found."""

from unittest.mock import patch

from tools.cache_savings.by_provider import get_function_effectiveness
from tools.llm.provider import LLMRequest, LLMResponse
from tools.llm.router import LLMRouter


class _Conn:
    def __init__(self, rows):
        self.rows = rows

    def execute(self, sql, params):
        return self

    def fetchall(self):
        return self.rows


def test_report_ranks_by_cache_writes_and_flags_writes_that_are_not_read():
    rows = [("qa", "anthropic", 4, 40, 900, 100),
            ("extract", "cli", 10, 100, 200, 800),
            ("chat", "ollama", 3, 30, 0, 0)]
    report = get_function_effectiveness(_Conn(rows), window_days=7)
    assert [r["function"] for r in report] == ["extract", "qa", "chat"]
    extract, qa, chat = report
    assert extract["read_per_write"] == 0.25 and extract["writes_exceed_reads"]
    assert qa["read_per_write"] == 9.0 and not qa["writes_exceed_reads"]
    assert chat["read_per_write"] is None and not chat["writes_exceed_reads"]


def test_cost_is_on_the_telemetry_row():
    router = LLMRouter.__new__(LLMRouter)
    router._config = {}
    response = LLMResponse(content="x", input_tokens=1000, output_tokens=1000)
    with patch("tools.llm.cost_intelligence.compute_cost_usd",
               return_value=(0.5, "priced")), \
         patch("tools.security.ai_telemetry_logger.AITelemetryLogger") as logger, \
         patch("tools.observability.provenance.prov_recorder.record_llm_call"):
        router._log_telemetry("qa", LLMRequest(), response, "m", "p", 1)
    assert logger.return_value.log_ai_interaction.call_args.kwargs["cost_usd"] == 0.5
    assert response.cost_basis == "priced"
