from __future__ import annotations

import math
import statistics
from collections.abc import Iterable
from datetime import datetime, timezone
from typing import Any

from .models import Point, Series


DEFAULT_RULES = {
    "z_score_threshold": 3.0,
    "change_pct_threshold": 50.0,
    "min_duration_points": 3,
}


def compress_series(series: Series, rules: dict[str, Any] | None = None) -> dict[str, Any]:
    active_rules = {**DEFAULT_RULES, **(rules or {})}
    points = sorted(series.points, key=lambda point: point.timestamp)
    values = [point.value for point in points]
    anomalies = detect_anomalies(points, active_rules)
    summary = summarize(points, anomalies)
    anomaly_indexes = _anomaly_indexes(points, anomalies)

    return {
        "unit": series.unit,
        "labels": series.labels,
        "summary": summary,
        "anomalies": anomalies,
        "samples": sample_points(points, anomaly_indexes),
        "interpretation_hint": series.interpretation_hint or interpretation_hint(series, summary, anomalies),
    }


def summarize(points: list[Point], anomalies: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    if not points:
        return {}

    values = [point.value for point in points]
    previous_values, current_values = _comparison_windows(values)
    previous = _mean(previous_values)
    current = _mean(current_values)
    change_pct = percent_change(previous, current)

    summary = {
        "current": round_number(current),
        "previous": round_number(previous),
        "change_pct": round_number(change_pct),
        "min": round_number(min(values)),
        "max": round_number(max(values)),
        "avg": round_number(_mean(values)),
        "p50": round_number(percentile(values, 50)),
        "p95": round_number(percentile(values, 95)),
        "latest": round_number(values[-1]),
        "trend": classify_trend(points, anomalies or []),
    }
    return summary


def classify_trend(points: list[Point], anomalies: list[dict[str, Any]] | None = None) -> str:
    if len(points) < 3:
        return "flat"

    values = [point.value for point in points]
    baseline = statistics.median(values[: max(1, int(len(values) * 0.6))])
    latest_window = values[max(0, int(len(values) * 0.8)) :]
    latest = _mean(latest_window)
    avg = _mean(values)
    stddev = statistics.pstdev(values) if len(values) > 1 else 0
    volatility = stddev / abs(avg) if avg else 0
    delta_pct = percent_change(baseline, latest)

    high_anomalies = [item for item in anomalies or [] if item.get("direction") == "spike"]
    low_anomalies = [item for item in anomalies or [] if item.get("direction") == "drop"]
    recovered = abs(percent_change(baseline, latest)) < 25 if baseline else False

    if high_anomalies and recovered:
        return "spike_then_recovery"
    if high_anomalies and delta_pct > 25:
        return "degraded"
    if high_anomalies:
        return "spike"
    if low_anomalies and recovered:
        return "recovering"
    if low_anomalies:
        return "drop"
    if volatility > 0.35:
        return "volatile"
    if delta_pct > 20:
        return "increasing"
    if delta_pct < -20:
        return "decreasing"
    return "flat"


def detect_anomalies(points: list[Point], rules: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    if len(points) < 3:
        return []

    active_rules = {**DEFAULT_RULES, **(rules or {})}
    z_threshold = float(active_rules["z_score_threshold"])
    change_threshold = float(active_rules["change_pct_threshold"])
    min_duration = int(active_rules["min_duration_points"])

    values = [point.value for point in points]
    baseline = statistics.median(values)
    mad = statistics.median(abs(value - baseline) for value in values)
    stdev = statistics.pstdev(values) if len(values) > 1 else 0

    flags: list[dict[str, Any] | None] = []
    for index, point in enumerate(points):
        change = percent_change(baseline, point.value)
        z_score = _robust_z(point.value, baseline, mad, stdev)
        is_anomaly = abs(change) >= change_threshold or abs(z_score) >= z_threshold
        if is_anomaly:
            flags.append(
                {
                    "index": index,
                    "change_pct": change,
                    "z_score": z_score,
                    "direction": "spike" if point.value >= baseline else "drop",
                }
            )
        else:
            flags.append(None)

    anomalies: list[dict[str, Any]] = []
    for segment in _contiguous_segments(flags):
        if len(segment) < min_duration:
            continue
        indexes = [item["index"] for item in segment]
        segment_points = [points[index] for index in indexes]
        segment_values = [point.value for point in segment_points]
        direction = _majority(item["direction"] for item in segment)
        peak_value = max(segment_values) if direction == "spike" else min(segment_values)
        peak_point = max(segment_points, key=lambda point: point.value) if direction == "spike" else min(segment_points, key=lambda point: point.value)
        max_change = max(abs(float(item["change_pct"])) for item in segment)
        max_z = max(abs(float(item["z_score"])) for item in segment if math.isfinite(float(item["z_score"])))
        severity = "high" if max_change > 100 or max_z > 4 else "medium"
        anomalies.append(
            {
                "range": f"{format_time(segment_points[0].timestamp)}-{format_time(segment_points[-1].timestamp)}",
                "duration_points": len(segment_points),
                "severity": severity,
                "direction": direction,
                "peak": round_number(peak_value),
                "peak_at": format_time(peak_point.timestamp),
                "baseline": round_number(baseline),
                "change_pct": round_number(max_change),
                "z_score": round_number(max_z),
                "note": _anomaly_note(direction, len(segment_points), peak_value, baseline),
            }
        )
    return anomalies


def sample_points(points: list[Point], anomaly_indexes: set[int]) -> dict[str, list[str]]:
    latest = points[-2:] if len(points) >= 2 else points
    normal_candidates = [(index, point) for index, point in enumerate(points) if index not in anomaly_indexes]
    if normal_candidates:
        normal_values = [point.value for _, point in normal_candidates]
        baseline = statistics.median(normal_values)
        normal = [point for _, point in sorted(normal_candidates, key=lambda item: abs(item[1].value - baseline))[:2]]
        normal.sort(key=lambda point: point.timestamp)
    else:
        normal = []

    anomaly = [point for index, point in enumerate(points) if index in anomaly_indexes]
    anomaly = sorted(anomaly, key=lambda point: abs(point.value), reverse=True)[:2]
    anomaly.sort(key=lambda point: point.timestamp)

    return {
        "normal": [format_sample(point) for point in normal],
        "anomaly": [format_sample(point) for point in anomaly],
        "latest": [format_sample(point) for point in latest],
    }


def group_compressed_metrics(metrics: dict[str, dict[str, Any]], series_list: list[Series]) -> dict[str, dict[str, Any]]:
    grouped: dict[str, dict[str, Any]] = {}
    for series in series_list:
        grouped.setdefault(series.group, {})[series.name] = metrics[series.name]
    return grouped


def percent_change(previous: float, current: float) -> float:
    if previous == 0:
        if current == 0:
            return 0.0
        return math.inf if current > 0 else -math.inf
    return ((current - previous) / abs(previous)) * 100


def percentile(values: list[float], percentile_value: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    rank = (len(ordered) - 1) * (percentile_value / 100)
    lower = math.floor(rank)
    upper = math.ceil(rank)
    if lower == upper:
        return ordered[int(rank)]
    weight = rank - lower
    return ordered[lower] * (1 - weight) + ordered[upper] * weight


def round_number(value: float) -> int | float | str:
    if math.isinf(value):
        return "inf" if value > 0 else "-inf"
    if math.isnan(value):
        return "nan"
    rounded = round(value, 3)
    if rounded == int(rounded):
        return int(rounded)
    return rounded


def format_time(timestamp: float) -> str:
    return datetime.fromtimestamp(timestamp, tz=timezone.utc).strftime("%H:%M")


def format_sample(point: Point) -> str:
    return f"{format_time(point.timestamp)}={round_number(point.value)}"


def interpretation_hint(series: Series, summary: dict[str, Any], anomalies: list[dict[str, Any]]) -> str:
    if anomalies:
        return f"{series.name} shows {summary.get('trend', 'anomalous')} behavior that may be relevant for incident analysis."
    return f"{series.name} appears {summary.get('trend', 'stable')} during the selected window."


def _comparison_windows(values: list[float]) -> tuple[list[float], list[float]]:
    if len(values) < 4:
        return values[:1], values[-1:]
    window_size = max(1, len(values) // 5)
    previous_start = max(0, len(values) - (window_size * 2))
    previous_end = max(previous_start + 1, len(values) - window_size)
    return values[previous_start:previous_end], values[-window_size:]


def _mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def _robust_z(value: float, baseline: float, mad: float, stdev: float) -> float:
    if mad > 0:
        return 0.6745 * (value - baseline) / mad
    if stdev > 0:
        return (value - baseline) / stdev
    if value == baseline:
        return 0.0
    return math.inf if value > baseline else -math.inf


def _contiguous_segments(flags: list[dict[str, Any] | None]) -> list[list[dict[str, Any]]]:
    segments: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []
    for item in flags:
        if item is None:
            if current:
                segments.append(current)
                current = []
        else:
            current.append(item)
    if current:
        segments.append(current)
    return segments


def _majority(values: Iterable[str]) -> str:
    counts: dict[str, int] = {}
    for value in values:
        counts[value] = counts.get(value, 0) + 1
    return max(counts, key=counts.get)


def _anomaly_indexes(points: list[Point], anomalies: list[dict[str, Any]]) -> set[int]:
    indexes: set[int] = set()
    point_ranges = {format_time(point.timestamp): index for index, point in enumerate(points)}
    for anomaly in anomalies:
        raw_range = str(anomaly.get("range") or "")
        if "-" not in raw_range:
            continue
        start, end = raw_range.split("-", 1)
        start_index = point_ranges.get(start)
        end_index = point_ranges.get(end)
        if start_index is None or end_index is None:
            continue
        indexes.update(range(start_index, end_index + 1))
    return indexes


def _anomaly_note(direction: str, duration_points: int, peak: float, baseline: float) -> str:
    change = abs(percent_change(baseline, peak))
    movement = "spiked" if direction == "spike" else "dropped"
    return f"value {movement} {round_number(change)}% from baseline for {duration_points} points"

