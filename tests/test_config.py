from __future__ import annotations

import base64
import os
import unittest
from unittest import mock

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


    def test_no_auth_yields_empty_headers(self) -> None:
        config = parse_config({"queries": [{"name": "up", "promql": "up"}]})
        self.assertEqual(config.prometheus_headers, {})

    def test_bearer_token_auth_with_env_expansion(self) -> None:
        with mock.patch.dict(os.environ, {"PROM_TOKEN": "secret-123"}):
            config = parse_config(
                {
                    "prometheus": {"auth": {"bearer_token": "${PROM_TOKEN}"}},
                    "queries": [{"name": "up", "promql": "up"}],
                }
            )
        self.assertEqual(config.prometheus_headers["Authorization"], "Bearer secret-123")

    def test_basic_auth_encodes_credentials(self) -> None:
        config = parse_config(
            {
                "prometheus": {"auth": {"basic": {"username": "alice", "password": "pw"}}},
                "queries": [{"name": "up", "promql": "up"}],
            }
        )
        expected = base64.b64encode(b"alice:pw").decode("ascii")
        self.assertEqual(config.prometheus_headers["Authorization"], f"Basic {expected}")

    def test_custom_headers_passed_through(self) -> None:
        config = parse_config(
            {
                "prometheus": {"auth": {"headers": {"X-Scope-OrgID": "tenant-a"}}},
                "queries": [{"name": "up", "promql": "up"}],
            }
        )
        self.assertEqual(config.prometheus_headers["X-Scope-OrgID"], "tenant-a")

    def test_missing_env_var_raises(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(ValueError):
                parse_config(
                    {
                        "prometheus": {"auth": {"bearer_token": "${NOT_SET_VAR}"}},
                        "queries": [{"name": "up", "promql": "up"}],
                    }
                )

    def test_bearer_and_basic_conflict_raises(self) -> None:
        with self.assertRaises(ValueError):
            parse_config(
                {
                    "prometheus": {
                        "auth": {"bearer_token": "t", "basic": {"username": "u", "password": "p"}}
                    },
                    "queries": [{"name": "up", "promql": "up"}],
                }
            )


if __name__ == "__main__":
    unittest.main()
