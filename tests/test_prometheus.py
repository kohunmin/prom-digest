from __future__ import annotations

import unittest

from prom_digest.models import QuerySpec
from prom_digest.prometheus import PrometheusClient, series_from_query_result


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


class PrometheusClientTest(unittest.TestCase):
    def test_query_range_sends_auth_headers(self) -> None:
        import json
        from unittest import mock

        captured: dict[str, object] = {}

        class FakeResponse:
            def read(self) -> bytes:
                return json.dumps(
                    {"status": "success", "data": {"resultType": "matrix", "result": []}}
                ).encode("utf-8")

            def __enter__(self) -> "FakeResponse":
                return self

            def __exit__(self, *args: object) -> None:
                return None

        def fake_urlopen(request, timeout):  # type: ignore[no-untyped-def]
            captured["headers"] = dict(request.headers)
            return FakeResponse()

        client = PrometheusClient(
            "http://prom:9090",
            headers={"Authorization": "Bearer abc"},
        )
        with mock.patch("urllib.request.urlopen", fake_urlopen):
            client.query_range("up", 1000.0, 2000.0, "1m")

        # urllib capitalizes header keys
        self.assertEqual(captured["headers"].get("Authorization"), "Bearer abc")


if __name__ == "__main__":
    unittest.main()

