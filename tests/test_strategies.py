from __future__ import annotations

from datetime import datetime, timezone
import unittest

from prom_digest.formatter import format_prompt
from prom_digest.models import Point, QuerySpec, RuntimeConfig, Series
from prom_digest.snapshot import build_snapshot
from prom_digest.strategies import normalize_strategy


def point(index: int, value: float) -> Point:
    base = datetime(2026, 5, 26, 12, 0, tzinfo=timezone.utc).timestamp()
    return Point(base + index * 60, value)


def series(name: str, query_name: str, values: list[float], labels: dict[str, str] | None = None) -> Series:
    return Series(
        name=name,
        query_name=query_name,
        group="latency" if "latency" in name else "reliability",
        unit="ms" if "latency" in name else "percent",
        labels=labels or {},
        points=[point(index, value) for index, value in enumerate(values)],
    )


class StrategyTest(unittest.TestCase):
    def test_hybrid_snapshot_adds_llm_sections(self) -> None:
        config = RuntimeConfig(
            prometheus_base_url="http://localhost:9090",
            timeout_seconds=10,
            scope={"service": "llm-gateway"},
            window="10m",
            step="1m",
            queries=[QuerySpec(name="latency_p95_ms", promql="latency")],
            compression_strategy="hybrid",
            anomaly_rules={"min_duration_points": 2},
        )
        start = datetime(2026, 5, 26, 12, 0, tzinfo=timezone.utc)
        output = build_snapshot(
            config,
            [
                series("latency_p95_ms", "latency_p95_ms", [100, 100, 100, 600, 650, 620, 110, 100]),
                series("timeout_rate_pct", "timeout_rate_pct", [1, 1, 1, 5, 8, 7, 1, 1]),
                series(
                    'provider_latency_p95_ms{provider="openai"}',
                    "provider_latency_p95_ms",
                    [90, 90, 550, 700, 680, 120, 90, 90],
                    {"provider": "openai"},
                ),
            ],
            start,
            start,
        )

        root = output["llm_metric_snapshot"]
        self.assertEqual(root["compression"]["strategy"], "hybrid")
        self.assertEqual(root["compression"]["policy"]["retention"], "full_metric_groups")
        self.assertIn("events", root)
        self.assertIn("incident_window", root)
        self.assertIn("top_offenders", root)
        self.assertIn("correlation_graph", root)
        self.assertIn("metric_groups", root["compression"]["retained_sections"])
        self.assertGreater(root["compression"]["approx_input_tokens"], 0)
        self.assertGreater(root["compression"]["approx_output_tokens"], 0)
        self.assertGreater(root["compression"]["point_reduction_pct"], 0)
        self.assertEqual(root["top_offenders"]["provider_latency_p95_ms"][0]["provider"], "openai")

    def test_token_budget_hybrid_has_default_budget(self) -> None:
        config = RuntimeConfig(
            prometheus_base_url="http://localhost:9090",
            timeout_seconds=10,
            scope={"service": "llm-gateway"},
            window="10m",
            step="1m",
            queries=[QuerySpec(name="latency_p95_ms", promql="latency")],
            compression_strategy="token_budget_hybrid",
            anomaly_rules={"min_duration_points": 2},
        )
        start = datetime(2026, 5, 26, 12, 0, tzinfo=timezone.utc)
        output = build_snapshot(
            config,
            [
                series("latency_p95_ms", "latency_p95_ms", [100, 100, 100, 600, 650, 620, 110, 100]),
                series("timeout_rate_pct", "timeout_rate_pct", [1, 1, 1, 5, 8, 7, 1, 1]),
            ],
            start,
            start,
        )

        compression = output["llm_metric_snapshot"]["compression"]
        self.assertEqual(compression["strategy"], "token_budget_hybrid")
        self.assertEqual(compression["token_budget"], 1200)
        self.assertEqual(compression["policy"]["retention"], "incident_first_budgeted")
        self.assertIn(compression["budget_status"], {"within_budget", "over_budget"})

    def test_ascii_chart_strategy_outputs_compact_charts(self) -> None:
        config = RuntimeConfig(
            prometheus_base_url="http://localhost:9090",
            timeout_seconds=10,
            scope={"service": "llm-gateway"},
            window="10m",
            step="1m",
            queries=[QuerySpec(name="latency_p95_ms", promql="latency")],
            compression_strategy="ascii_chart",
            anomaly_rules={"min_duration_points": 2},
        )
        start = datetime(2026, 5, 26, 12, 0, tzinfo=timezone.utc)
        output = build_snapshot(
            config,
            [
                series("latency_p95_ms", "latency_p95_ms", [100, 100, 100, 600, 650, 620, 110, 100]),
                series("timeout_rate_pct", "timeout_rate_pct", [1, 1, 1, 5, 8, 7, 1, 1]),
            ],
            start,
            start,
        )

        root = output["llm_metric_snapshot"]
        chart = root["metric_charts"]["latency_p95_ms"]
        self.assertEqual(root["compression"]["strategy"], "ascii_chart")
        self.assertEqual(root["metric_groups"], {})
        self.assertEqual(root["compression"]["policy"]["retention"], "metric_charts_with_events")
        self.assertIn("metric_charts", root["compression"]["retained_sections"])
        self.assertGreaterEqual(len(chart["plot"]), 10)
        self.assertIn("*", "\n".join(chart["plot"]))
        self.assertIn("|", chart["plot"][0])
        self.assertIn("+", chart["plot"][-2])

    def test_hex_shape_strategy_outputs_quantized_shapes(self) -> None:
        config = RuntimeConfig(
            prometheus_base_url="http://localhost:9090",
            timeout_seconds=10,
            scope={"service": "llm-gateway"},
            window="10m",
            step="1m",
            queries=[QuerySpec(name="latency_p95_ms", promql="latency")],
            compression_strategy="hex_shape",
            anomaly_rules={"min_duration_points": 2},
        )
        start = datetime(2026, 5, 26, 12, 0, tzinfo=timezone.utc)
        output = build_snapshot(
            config,
            [
                series("latency_p95_ms", "latency_p95_ms", [100, 100, 100, 600, 650, 620, 110, 100]),
                series("timeout_rate_pct", "timeout_rate_pct", [1, 1, 1, 5, 8, 7, 1, 1]),
            ],
            start,
            start,
        )

        root = output["llm_metric_snapshot"]
        shape = root["hex_shapes"]["metrics"]["lat_p95"]
        self.assertEqual(root["compression"]["strategy"], "hex_shape")
        self.assertEqual(root["metric_groups"], {})
        self.assertIn("hex_shapes", root["compression"]["retained_sections"])
        self.assertEqual(len(shape["hex"]), 8)
        self.assertIn("^", shape["anom"])
        self.assertEqual(shape["scale"], [100, 650])

    def test_token_budget_hex_hybrid_keeps_structure_and_hex(self) -> None:
        config = RuntimeConfig(
            prometheus_base_url="http://localhost:9090",
            timeout_seconds=10,
            scope={"service": "llm-gateway"},
            window="10m",
            step="1m",
            queries=[QuerySpec(name="latency_p95_ms", promql="latency")],
            compression_strategy="token_budget_hex_hybrid",
            anomaly_rules={"min_duration_points": 2},
        )
        start = datetime(2026, 5, 26, 12, 0, tzinfo=timezone.utc)
        output = build_snapshot(
            config,
            [
                series("latency_p95_ms", "latency_p95_ms", [100, 100, 100, 600, 650, 620, 110, 100]),
                series(
                    'provider_latency_p95_ms{provider="openai"}',
                    "provider_latency_p95_ms",
                    [90, 90, 550, 700, 680, 120, 90, 90],
                    {"provider": "openai"},
                ),
            ],
            start,
            start,
        )

        root = output["llm_metric_snapshot"]
        self.assertEqual(root["compression"]["strategy"], "token_budget_hex_hybrid")
        self.assertEqual(root["compression"]["token_budget"], 1200)
        self.assertIn("events", root["compression"]["retained_sections"])
        self.assertIn("top_offenders", root["compression"]["retained_sections"])
        self.assertIn("hex_shapes", root["compression"]["retained_sections"])

    def test_prompt_uses_hybrid_evidence(self) -> None:
        config = RuntimeConfig(
            prometheus_base_url="http://localhost:9090",
            timeout_seconds=10,
            scope={"service": "llm-gateway"},
            window="10m",
            step="1m",
            queries=[QuerySpec(name="latency_p95_ms", promql="latency")],
            compression_strategy="hybrid",
            anomaly_rules={"min_duration_points": 2},
        )
        start = datetime(2026, 5, 26, 12, 0, tzinfo=timezone.utc)
        output = build_snapshot(
            config,
            [
                series("latency_p95_ms", "latency_p95_ms", [100, 100, 100, 600, 650, 620, 110, 100]),
                series("timeout_rate_pct", "timeout_rate_pct", [1, 1, 1, 5, 8, 7, 1, 1]),
            ],
            start,
            start,
        )

        prompt = format_prompt(output)

        self.assertIn("event=latency_timeout_spike", prompt)
        self.assertIn("incident_window=", prompt)

    def test_strategy_normalization(self) -> None:
        self.assertEqual(normalize_strategy("token-budget"), "token_budget_hybrid")
        self.assertEqual(normalize_strategy("charts"), "ascii_chart")
        self.assertEqual(normalize_strategy("hex"), "hex_shape")
        self.assertEqual(normalize_strategy("token-budget-hex"), "token_budget_hex_hybrid")
        with self.assertRaises(ValueError):
            normalize_strategy("unknown")


if __name__ == "__main__":
    unittest.main()
