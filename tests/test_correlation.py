from __future__ import annotations

from datetime import datetime, timezone
import unittest

from prom_digest.correlation import correlations
from prom_digest.models import Point, Series


def series(name: str, values: list[float]) -> Series:
    base = datetime(2026, 5, 26, 12, 0, tzinfo=timezone.utc).timestamp()
    return Series(
        name=name,
        query_name=name,
        group="test",
        unit="",
        labels={},
        points=[Point(base + index * 60, value) for index, value in enumerate(values)],
    )


class CorrelationTest(unittest.TestCase):
    def test_strong_positive(self) -> None:
        output = correlations(
            [
                series("latency_p95_ms", [1, 2, 3, 4, 5]),
                series("timeout_rate_pct", [2, 4, 6, 8, 10]),
            ]
        )

        self.assertEqual(output[0]["relation"], "strong_positive")
        self.assertEqual(output[0]["score"], 1)


if __name__ == "__main__":
    unittest.main()

