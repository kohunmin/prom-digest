from __future__ import annotations

from datetime import datetime, timezone
import unittest

from prom_digest.models import Point, QuerySpec, RuntimeConfig, Series
from prom_digest.snapshot import build_snapshot


class SnapshotTest(unittest.TestCase):
    def test_builds_llm_metric_snapshot(self) -> None:
        start = datetime(2026, 5, 26, 12, 0, tzinfo=timezone.utc)
        points = [Point(start.timestamp() + index * 60, value) for index, value in enumerate([1, 1, 1, 9, 9, 9, 1])]
        config = RuntimeConfig(
            prometheus_base_url="http://localhost:9090",
            timeout_seconds=10,
            scope={"service": "llm-gateway", "env": "prod"},
            window="7m",
            step="1m",
            queries=[QuerySpec(name="latency", promql="latency")],
            anomaly_rules={"min_duration_points": 2},
            recommended_next_queries=[{"name": "next", "promql": "up"}],
        )
        series = Series(
            name="latency",
            query_name="latency",
            group="latency",
            unit="ms",
            labels={},
            points=points,
        )

        snapshot = build_snapshot(config, [series], start, start)

        root = snapshot["llm_metric_snapshot"]
        self.assertEqual(root["scope"]["service"], "llm-gateway")
        self.assertIn("latency", root["metric_groups"])
        self.assertEqual(root["recommended_next_queries"][0]["name"], "next")


if __name__ == "__main__":
    unittest.main()

