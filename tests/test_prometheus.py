from __future__ import annotations

import unittest

from prom_digest.models import QuerySpec
from prom_digest.prometheus import series_from_query_result


class PrometheusParsingTest(unittest.TestCase):
    def test_parses_matrix_result(self) -> None:
        query = QuerySpec(name="up", promql="up", group="health", unit="bool")
        payload = {
            "status": "success",
            "data": {
                "resultType": "matrix",
                "result": [
                    {
                        "metric": {"job": "prometheus", "instance": "localhost:9090"},
                        "values": [[1000, "1"], [1060, "1"]],
                    }
                ],
            },
        }

        series = series_from_query_result(query, payload)

        self.assertEqual(len(series), 1)
        self.assertEqual(series[0].name, "up")
        self.assertEqual(series[0].points[0].value, 1)

    def test_suffixes_multi_series_with_labels(self) -> None:
        query = QuerySpec(name="up", promql="up")
        payload = {
            "status": "success",
            "data": {
                "resultType": "matrix",
                "result": [
                    {"metric": {"instance": "a"}, "values": [[1000, "1"]]},
                    {"metric": {"instance": "b"}, "values": [[1000, "0"]]},
                ],
            },
        }

        series = series_from_query_result(query, payload)

        self.assertEqual(series[0].name, 'up{instance="a"}')
        self.assertEqual(series[1].name, 'up{instance="b"}')


if __name__ == "__main__":
    unittest.main()

