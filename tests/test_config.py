from __future__ import annotations

import unittest

from prom_digest.config import parse_config


class ConfigTest(unittest.TestCase):
    def test_parses_flat_queries_and_substitutes_scope(self) -> None:
        config = parse_config(
            {
                "prometheus": {"base_url": "http://prometheus:9090"},
                "scope": {"service": "api"},
                "queries": [
                    {
                        "name": "rpm",
                        "group": "traffic",
                        "unit": "rpm",
                        "promql": 'sum(rate(http_requests_total{service="$service"}[1m])) * 60',
                    }
                ],
            }
        )

        self.assertEqual(config.prometheus_base_url, "http://prometheus:9090")
        self.assertEqual(config.queries[0].group, "traffic")
        self.assertIn('service="api"', config.queries[0].promql)

    def test_parses_profile_queries(self) -> None:
        config = parse_config(
            {
                "profile": "llm_service",
                "scope": {"service": "llm-gateway"},
                "profiles": {
                    "llm_service": {
                        "queries": {
                            "latency": [
                                {
                                    "name": "first_token_p95_ms",
                                    "unit": "ms",
                                    "promql": 'histogram_quantile(0.95, sum(rate(metric{service="$service"}[5m])) by (le))',
                                }
                            ]
                        }
                    }
                },
            }
        )

        self.assertEqual(len(config.queries), 1)
        self.assertEqual(config.queries[0].group, "latency")
        self.assertIn("llm-gateway", config.queries[0].promql)

    def test_parses_compression_config(self) -> None:
        config = parse_config(
            {
                "compression": {"strategy": "hybrid", "token_budget": 1500},
                "queries": [{"name": "up", "promql": "up"}],
            }
        )

        self.assertEqual(config.compression_strategy, "hybrid")
        self.assertEqual(config.token_budget, 1500)


if __name__ == "__main__":
    unittest.main()
