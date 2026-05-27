from __future__ import annotations

import io
import json
import unittest
from contextlib import redirect_stdout

from prom_digest.cli import main


class CliTest(unittest.TestCase):
    def test_snapshot_demo_fixture_does_not_need_prometheus(self) -> None:
        stdout = io.StringIO()

        with redirect_stdout(stdout):
            code = main(
                [
                    "snapshot",
                    "--demo-fixture",
                    "llm-gateway",
                    "--compression",
                    "hybrid",
                    "--format",
                    "json",
                ]
            )

        self.assertEqual(code, 0)
        root = json.loads(stdout.getvalue())["llm_metric_snapshot"]
        self.assertEqual(root["compression"]["strategy"], "hybrid")
        self.assertEqual(root["scope"]["source"], "demo_fixture:llm-gateway")
        self.assertIn("events", root)
        self.assertIn("metric_groups", root["compression"]["retained_sections"])
        self.assertGreater(root["compression"]["approx_input_tokens"], 0)
        self.assertGreater(root["compression"]["approx_output_tokens"], 0)

    def test_prompt_demo_fixture_defaults_to_hybrid(self) -> None:
        stdout = io.StringIO()

        with redirect_stdout(stdout):
            code = main(["prompt", "--demo-fixture", "llm-gateway"])

        self.assertEqual(code, 0)
        prompt = stdout.getvalue()
        self.assertIn("event=latency_timeout_spike", prompt)
        self.assertIn("top_offender provider_latency_p95_ms", prompt)

    def test_complex_demo_fixture_snapshot(self) -> None:
        stdout = io.StringIO()

        with redirect_stdout(stdout):
            code = main(
                [
                    "snapshot",
                    "--demo-fixture",
                    "complex-llm-gateway",
                    "--compression",
                    "ascii_chart",
                    "--format",
                    "json",
                ]
            )

        self.assertEqual(code, 0)
        root = json.loads(stdout.getvalue())["llm_metric_snapshot"]
        self.assertEqual(root["scope"]["source"], "demo_fixture:complex-llm-gateway")
        self.assertEqual(root["compression"]["strategy"], "ascii_chart")
        self.assertIn("provider_model_route_latency_p95_ms", str(root["metric_charts"]))


if __name__ == "__main__":
    unittest.main()
