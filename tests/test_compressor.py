from __future__ import annotations

from datetime import datetime, timezone
import unittest

from prom_digest.compressor import compress_series, detect_anomalies
from prom_digest.models import Point, Series


def point(index: int, value: float) -> Point:
    base = datetime(2026, 5, 26, 12, 0, tzinfo=timezone.utc).timestamp()
    return Point(base + index * 60, value)


class CompressorTest(unittest.TestCase):
    def test_detects_spike_window(self) -> None:
        values = [100, 102, 101, 98, 100, 500, 520, 510, 103, 101]
        anomalies = detect_anomalies([point(index, value) for index, value in enumerate(values)])

        self.assertEqual(len(anomalies), 1)
        self.assertEqual(anomalies[0]["severity"], "high")
        self.assertEqual(anomalies[0]["direction"], "spike")
        self.assertEqual(anomalies[0]["peak"], 520)

    def test_compresses_samples_and_trend(self) -> None:
        values = [100, 102, 101, 98, 100, 500, 520, 510, 103, 101]
        series = Series(
            name="latency_p95_ms",
            query_name="latency_p95_ms",
            group="latency",
            unit="ms",
            labels={},
            points=[point(index, value) for index, value in enumerate(values)],
        )

        compressed = compress_series(series)

        self.assertEqual(compressed["summary"]["trend"], "spike_then_recovery")
        self.assertEqual(len(compressed["samples"]["latest"]), 2)
        self.assertTrue(compressed["samples"]["anomaly"])


if __name__ == "__main__":
    unittest.main()

