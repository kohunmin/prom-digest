from __future__ import annotations

import unittest

from prom_digest.evaluation import compare_compression_methods, fixture_by_name, synthetic_llm_gateway_fixture
from prom_digest.evaluation import build_method_outputs


class EvaluationTest(unittest.TestCase):
    def test_compares_all_methods(self) -> None:
        comparison = compare_compression_methods()
        methods = {row["method"] for row in comparison["results"]}

        self.assertIn("raw_prometheus", methods)
        self.assertIn("event_first", methods)
        self.assertIn("ascii_chart", methods)
        self.assertIn("hex_shape", methods)
        self.assertIn("hybrid", methods)
        self.assertIn("token_budget_hybrid", methods)
        self.assertIn("token_budget_hex_hybrid", methods)
        self.assertGreater(comparison["baseline"]["raw_points"], 0)

    def test_event_first_keeps_latency_timeout_event(self) -> None:
        fixture = synthetic_llm_gateway_fixture()
        outputs = build_method_outputs(fixture)
        event_text = str(outputs["event_first"])

        self.assertIn("latency", event_text)
        self.assertIn("timeout", event_text)

    def test_top_k_offender_identifies_openai(self) -> None:
        fixture = synthetic_llm_gateway_fixture()
        outputs = build_method_outputs(fixture)
        offenders = outputs["top_k_offender"]["top_offenders"]["provider_latency_p95_ms"]

        self.assertEqual(offenders[0]["provider"], "openai")

    def test_complex_fixture_compares_ascii_chart(self) -> None:
        fixture = fixture_by_name("complex-llm-gateway")
        comparison = compare_compression_methods(fixture_name="complex-llm-gateway")
        methods = {row["method"]: row for row in comparison["results"]}

        self.assertGreater(len(fixture.series), 10)
        self.assertIn("ascii_chart", methods)
        self.assertGreater(comparison["baseline"]["raw_points"], 1000)
        self.assertEqual(fixture.ground_truth["provider"], "openai")


if __name__ == "__main__":
    unittest.main()
