from __future__ import annotations

import json
import math
import urllib.parse
import urllib.request
from typing import Any

from .models import Point, QuerySpec, Series


class PrometheusAPIError(RuntimeError):
    pass


class PrometheusClient:
    def __init__(
        self,
        base_url: str,
        timeout_seconds: float = 10.0,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds
        self.headers = dict(headers or {})

    def query_range(self, query: str, start: float, end: float, step: str) -> dict[str, Any]:
        params = urllib.parse.urlencode(
            {
                "query": query,
                "start": f"{start:.3f}",
                "end": f"{end:.3f}",
                "step": step,
            }
        )
        url = f"{self.base_url}/api/v1/query_range?{params}"
        request = urllib.request.Request(url, headers={"accept": "application/json", **self.headers})
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except Exception as exc:  # pragma: no cover - exercised against real Prometheus
            raise PrometheusAPIError(f"Prometheus query_range failed: {exc}") from exc

        if payload.get("status") != "success":
            error = payload.get("error") or "unknown error"
            error_type = payload.get("errorType") or "error"
            raise PrometheusAPIError(f"Prometheus returned {error_type}: {error}")
        return payload


def series_from_query_result(query: QuerySpec, payload: dict[str, Any]) -> list[Series]:
    data = payload.get("data") or {}
    result_type = data.get("resultType")
    if result_type != "matrix":
        raise PrometheusAPIError(f"expected query_range matrix result, got {result_type!r}")

    result = data.get("result") or []
    series: list[Series] = []
    multi = len(result) > 1
    for item in result:
        labels = {str(k): str(v) for k, v in (item.get("metric") or {}).items()}
        points = _parse_points(item.get("values") or [])
        if not points:
            continue
        name = query.name
        if multi:
            suffix = _label_suffix(labels)
            if suffix:
                name = f"{query.name}{suffix}"
        series.append(
            Series(
                name=name,
                query_name=query.name,
                group=query.group,
                unit=query.unit,
                labels=labels,
                points=points,
                importance=query.importance,
                interpretation_hint=query.interpretation_hint,
            )
        )
    return series


def _parse_points(values: list[Any]) -> list[Point]:
    points: list[Point] = []
    for raw in values:
        if not isinstance(raw, list) or len(raw) != 2:
            continue
        try:
            timestamp = float(raw[0])
            value = float(raw[1])
        except (TypeError, ValueError):
            continue
        if math.isfinite(timestamp) and math.isfinite(value):
            points.append(Point(timestamp=timestamp, value=value))
    return points


def _label_suffix(labels: dict[str, str]) -> str:
    visible = {k: v for k, v in labels.items() if k != "__name__"}
    if not visible:
        return ""
    parts = [f'{key}="{visible[key]}"' for key in sorted(visible)]
    return "{" + ",".join(parts) + "}"

