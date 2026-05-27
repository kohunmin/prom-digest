from __future__ import annotations

import json
import math
from typing import Any

from .compressor import detect_anomalies, format_time, percentile, round_number
from .models import Series


SUPPORTED_COMPRESSION_STRATEGIES = (
    "metric_snapshot",
    "event_first",
    "piecewise_shape",
    "before_during_after",
    "top_k_offender",
    "correlation_graph_lag",
    "ascii_chart",
    "hex_shape",
    "hybrid",
    "token_budget_hybrid",
    "token_budget_hex_hybrid",
)

DEFAULT_TOKEN_BUDGET = 1200
ASCII_CHART_WIDTH = 32
ASCII_CHART_HEIGHT = 8
HEX_SHAPE_WIDTH = 32
HEX_ALPHABET = "0123456789ABCDEF"


def normalize_strategy(strategy: str | None) -> str:
    value = (strategy or "metric_snapshot").strip().lower().replace("-", "_")
    if value == "default":
        value = "metric_snapshot"
    if value == "token_budget":
        value = "token_budget_hybrid"
    if value in {"ascii", "chart", "charts", "ascii_charts"}:
        value = "ascii_chart"
    if value in {"hex", "hex_chart", "hex_charts", "hex_shapes"}:
        value = "hex_shape"
    if value in {"token_budget_hex", "hex_hybrid", "token_hex_hybrid"}:
        value = "token_budget_hex_hybrid"
    if value not in SUPPORTED_COMPRESSION_STRATEGIES:
        supported = ", ".join(SUPPORTED_COMPRESSION_STRATEGIES)
        raise ValueError(f"unsupported compression strategy {strategy!r}; supported: {supported}")
    return value


def apply_strategy_sections(
    root: dict[str, Any],
    series_list: list[Series],
    compressed: dict[str, dict[str, Any]],
    strategy: str,
    anomaly_rules: dict[str, Any],
    token_budget: int | None = None,
) -> dict[str, Any]:
    normalized = normalize_strategy(strategy)
    effective_token_budget = _effective_token_budget(normalized, token_budget)
    raw_points = raw_point_count(series_list)

    root["compression"] = {
        "strategy": normalized,
        "raw_points": raw_points,
        "series_count": len(series_list),
        "metric_count": len(compressed),
        "token_budget": effective_token_budget,
        "approx_input_tokens": approx_raw_prometheus_tokens(series_list),
        "policy": _compression_policy(normalized, effective_token_budget),
        "dropped": ["raw_points"],
    }

    if normalized in {"event_first", "ascii_chart", "hex_shape", "hybrid", "token_budget_hybrid", "token_budget_hex_hybrid"}:
        root["events"] = event_first_section(series_list, compressed)

    if normalized == "piecewise_shape":
        root["shape_segments"] = piecewise_shape_section(series_list)

    if normalized in {"before_during_after", "hybrid", "token_budget_hybrid"}:
        root["incident_window"] = before_during_after_section(series_list, anomaly_rules)

    if normalized in {"top_k_offender", "hybrid", "token_budget_hybrid", "token_budget_hex_hybrid"}:
        root["top_offenders"] = top_k_offenders_section(series_list)

    if normalized in {"correlation_graph_lag", "hybrid", "token_budget_hybrid", "token_budget_hex_hybrid"}:
        root["correlation_graph"] = correlation_graph_lag_section(series_list)

    if normalized == "ascii_chart":
        root["metric_charts"] = ascii_chart_section(series_list, compressed)
        _compact_for_ascii_chart(root)

    if normalized in {"hex_shape", "token_budget_hex_hybrid"}:
        root["hex_shapes"] = hex_shape_section(series_list, compressed)
        _compact_for_hex_shape(root)
        if normalized == "token_budget_hex_hybrid":
            _compact_for_token_budget_hex_hybrid(root)

    if normalized in {"token_budget_hybrid", "token_budget_hex_hybrid"} or (normalized == "hybrid" and effective_token_budget):
        _prune_to_budget(root, effective_token_budget)

    _finalize_compression_metadata(root)
    if effective_token_budget and approx_tokens(root) > effective_token_budget:
        _prune_to_budget(root, effective_token_budget)
        _finalize_compression_metadata(root)
    return root


def event_first_section(series_list: list[Series], compressed: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    metric_anomalies: list[dict[str, Any]] = []
    for series in series_list:
        metric = compressed.get(series.name) or {}
        for anomaly in metric.get("anomalies") or []:
            metric_anomalies.append({"metric": series.name, "group": series.group, **anomaly})

    events = []
    for group in _group_overlapping_anomalies(metric_anomalies):
        affected = [item["metric"] for item in group]
        severities = [item.get("severity", "medium") for item in group]
        events.append(
            {
                "type": _event_type(affected),
                "range": _merged_range([str(item["range"]) for item in group]),
                "severity": "high" if "high" in severities else "medium",
                "affected_metrics": affected,
                "status": "recovered" if _appears_recovered(series_list, affected) else "active_or_degraded",
                "evidence": [
                    f"{item['metric']} peak={item.get('peak')} baseline={item.get('baseline')}"
                    for item in group
                ],
            }
        )
    return events


def piecewise_shape_section(series_list: list[Series]) -> dict[str, Any]:
    return {
        series.name: {
            "unit": series.unit,
            "segments": _shape_segments(series.points),
        }
        for series in series_list
    }


def before_during_after_section(series_list: list[Series], anomaly_rules: dict[str, Any]) -> dict[str, Any]:
    all_anomalies = []
    for series in series_list:
        all_anomalies.extend(detect_anomalies(series.points, anomaly_rules))

    incident_range = _incident_indexes(series_list, all_anomalies)
    return {
        "range": _index_range_to_time(series_list, incident_range),
        "metrics": {
            series.name: {
                "unit": series.unit,
                "before": _window_stats(series.points[: incident_range[0]]),
                "during": _window_stats(series.points[incident_range[0] : incident_range[1] + 1]),
                "after": _window_stats(series.points[incident_range[1] + 1 :]),
            }
            for series in series_list
        },
    }


def top_k_offenders_section(series_list: list[Series], limit: int = 3) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for series in series_list:
        if not series.labels:
            continue
        values = [point.value for point in series.points]
        peak = max(values) if values else 0
        grouped.setdefault(series.query_name, []).append(
            {
                "metric": series.name,
                **series.labels,
                "peak": round_number(peak),
                "avg": round_number(sum(values) / len(values)) if values else 0,
                "p95": round_number(percentile(values, 95)),
            }
        )

    output: dict[str, list[dict[str, Any]]] = {}
    for query_name, rows in grouped.items():
        rows.sort(key=lambda row: float(row["peak"]), reverse=True)
        total_peak = sum(float(row["peak"]) for row in rows) or 1
        output[query_name] = [
            {**row, "contribution_pct": round_number((float(row["peak"]) / total_peak) * 100)}
            for row in rows[:limit]
        ]
    return output


def correlation_graph_lag_section(series_list: list[Series], max_lag_points: int = 5) -> dict[str, Any]:
    edges = []
    for index, source in enumerate(series_list):
        for target in series_list[index + 1 :]:
            if not (_has_incident_signal(source) and _has_incident_signal(target)):
                continue
            best = _best_lagged_correlation(source, target, max_lag_points)
            if best is None or abs(best["score"]) < 0.65:
                continue
            if best["lag_points"] < 0:
                source_name, target_name = target.name, source.name
                lag_points = abs(best["lag_points"])
            else:
                source_name, target_name = source.name, target.name
                lag_points = best["lag_points"]
            edges.append(
                {
                    "from": source_name,
                    "to": target_name,
                    "score": round(best["score"], 3),
                    "lag": f"{lag_points}m",
                    "relation": "positive" if best["score"] >= 0 else "negative",
                }
            )

    edges.sort(key=lambda edge: abs(float(edge["score"])), reverse=True)
    return {
        "root_candidates": _root_candidates(edges),
        "edges": edges[:10],
    }


def ascii_chart_section(
    series_list: list[Series],
    compressed: dict[str, dict[str, Any]],
    width: int = ASCII_CHART_WIDTH,
) -> dict[str, dict[str, Any]]:
    return {
        series.name: _ascii_chart(series, compressed.get(series.name) or {}, width)
        for series in series_list
        if series.points
    }


def hex_shape_section(
    series_list: list[Series],
    compressed: dict[str, dict[str, Any]],
    width: int = HEX_SHAPE_WIDTH,
) -> dict[str, Any]:
    return {
        "encoding": "hex16_buckets",
        "width": width,
        "legend": "0=min F=max left_to_right=time anom=.N/^N run-length mask",
        "metrics": {
            _short_metric_key(series): _hex_shape(series, compressed.get(series.name) or {}, width)
            for series in series_list
            if series.points
        },
    }


def raw_point_count(series_list: list[Series]) -> int:
    return sum(len(series.points) for series in series_list)


def approx_raw_prometheus_tokens(series_list: list[Series]) -> int:
    return approx_tokens(
        {
            "status": "success",
            "data": {
                "resultType": "matrix",
                "result": [
                    {
                        "metric": {"__name__": series.query_name, **series.labels},
                        "values": [
                            [point.timestamp, str(round_number(point.value))]
                            for point in series.points
                        ],
                    }
                    for series in series_list
                ],
            },
        }
    )


def approx_tokens(payload: Any) -> int:
    text = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return max(1, math.ceil(len(text) / 4))


def _effective_token_budget(strategy: str, token_budget: int | None) -> int | None:
    if token_budget is not None:
        return token_budget
    if strategy in {"token_budget_hybrid", "token_budget_hex_hybrid"}:
        return DEFAULT_TOKEN_BUDGET
    return None


def _compression_policy(strategy: str, token_budget: int | None) -> dict[str, Any]:
    if strategy == "hybrid":
        return {
            "retention": "full_metric_groups",
            "pruning": "only_when_token_budget_is_set",
        }
    if strategy == "token_budget_hybrid":
        return {
            "retention": "incident_first_budgeted",
            "pruning": "drop_samples_non_incident_metrics_redundant_correlations_and_extra_offenders",
            "default_token_budget": DEFAULT_TOKEN_BUDGET,
        }
    if strategy == "token_budget_hex_hybrid":
        return {
            "retention": "incident_structure_plus_hex_shapes",
            "pruning": "drop_metric_groups_incident_window_samples_and_redundant_edges",
            "default_token_budget": DEFAULT_TOKEN_BUDGET,
            "hex_width": HEX_SHAPE_WIDTH,
        }
    if strategy == "ascii_chart":
        return {
            "retention": "metric_charts_with_events",
            "pruning": "drop_metric_groups_and_weak_correlations",
            "chart_width": ASCII_CHART_WIDTH,
            "chart_height": ASCII_CHART_HEIGHT,
        }
    if strategy == "hex_shape":
        return {
            "retention": "hex16_metric_shapes_with_events",
            "pruning": "drop_metric_groups_and_weak_correlations",
            "hex_width": HEX_SHAPE_WIDTH,
        }
    return {
        "retention": "strategy_specific",
        "pruning": "none_unless_token_budget_is_set",
        "token_budget": token_budget,
    }


def _finalize_compression_metadata(root: dict[str, Any]) -> None:
    compression = root.setdefault("compression", {})
    raw_points = int(compression.get("raw_points") or 0)
    retained_samples = _retained_sample_count(root)
    input_tokens = int(compression.get("approx_input_tokens") or 0)
    token_budget = compression.get("token_budget")

    compression["retained_sections"] = _retained_sections(root)
    compression["retained_sample_points"] = retained_samples
    compression["dropped_sample_points"] = max(0, raw_points - retained_samples)
    compression["point_reduction_ratio"] = round_number(raw_points / max(retained_samples, 1))
    compression["point_reduction_pct"] = _reduction_pct(raw_points, retained_samples)

    for _ in range(2):
        output_tokens = approx_tokens(root)
        compression["approx_output_tokens"] = output_tokens
        compression["token_reduction_ratio"] = round_number(input_tokens / max(output_tokens, 1))
        compression["token_reduction_pct"] = _reduction_pct(input_tokens, output_tokens)
        if token_budget:
            compression["budget_status"] = "within_budget" if output_tokens <= int(token_budget) else "over_budget"


def _retained_sections(root: dict[str, Any]) -> list[str]:
    ordered = [
        "executive_summary",
        "events",
        "incident_window",
        "metric_groups",
        "top_offenders",
        "correlation_graph",
        "metric_charts",
        "hex_shapes",
        "shape_segments",
        "correlations",
        "recommended_next_queries",
    ]
    return [name for name in ordered if root.get(name)]


def _reduction_pct(input_count: int, output_count: int) -> int | float:
    if input_count <= 0:
        return 0
    return round_number((1 - (output_count / input_count)) * 100)


def _prune_to_budget(root: dict[str, Any], token_budget: int | None) -> None:
    if not token_budget or token_budget <= 0 or approx_tokens(root) <= token_budget:
        return

    compression = root.setdefault("compression", {})
    dropped = compression.setdefault("dropped", [])

    root["correlations"] = root.get("correlations", [])[:5]
    _append_drop(dropped, "weak_correlations")

    for group in (root.get("metric_groups") or {}).values():
        for metric in group.values():
            samples = metric.get("samples") or {}
            if samples:
                samples["normal"] = samples.get("normal", [])[:1]
                samples["anomaly"] = samples.get("anomaly", [])[:2]
                samples["latest"] = samples.get("latest", [])[-1:]
    _append_drop(dropped, "extra_samples")

    if approx_tokens(root) <= token_budget:
        return

    for group in (root.get("metric_groups") or {}).values():
        for metric in group.values():
            if not metric.get("anomalies"):
                metric.pop("samples", None)
    _append_drop(dropped, "non_anomalous_metric_samples")

    if approx_tokens(root) <= token_budget:
        return

    important_metrics = _important_metrics(root)
    incident_window = root.get("incident_window") or {}
    incident_metrics = incident_window.get("metrics")
    if important_metrics and isinstance(incident_metrics, dict):
        incident_window["metrics"] = {
            name: value
            for name, value in incident_metrics.items()
            if name in important_metrics
        }
        _append_drop(dropped, "non_incident_window_metrics")

    if approx_tokens(root) <= token_budget:
        return

    metric_groups = root.get("metric_groups") or {}
    if important_metrics:
        for group_name, metrics in list(metric_groups.items()):
            metric_groups[group_name] = {
                name: value
                for name, value in metrics.items()
                if name in important_metrics or value.get("anomalies")
            }
            if not metric_groups[group_name]:
                del metric_groups[group_name]
        _append_drop(dropped, "non_incident_metric_groups")

    if approx_tokens(root) <= token_budget:
        return

    for group in (root.get("metric_groups") or {}).values():
        for metric in group.values():
            metric.pop("samples", None)
            metric.pop("labels", None)
    _append_drop(dropped, "remaining_samples_and_labels")

    if approx_tokens(root) <= token_budget:
        return

    if root.get("metric_groups"):
        root["metric_groups"] = {}
        _append_drop(dropped, "metric_groups")

    if approx_tokens(root) <= token_budget:
        return

    top_offenders = root.get("top_offenders") or {}
    for query_name, rows in list(top_offenders.items()):
        top_offenders[query_name] = rows[:1]
    if top_offenders:
        _append_drop(dropped, "extra_top_offenders")

    if approx_tokens(root) <= token_budget:
        return

    root["correlations"] = []
    _append_drop(dropped, "correlation_summary")

    if approx_tokens(root) <= token_budget:
        return

    graph = root.get("correlation_graph") or {}
    if graph.get("edges"):
        graph["edges"] = graph["edges"][:2]
        _append_drop(dropped, "extra_correlation_graph_edges")

    if approx_tokens(root) <= token_budget:
        return

    if root.get("recommended_next_queries"):
        root["recommended_next_queries"] = []
        _append_drop(dropped, "recommended_next_queries")

    if approx_tokens(root) <= token_budget:
        return

    priority_metrics = _priority_metric_names(root, limit=5)
    incident_window = root.get("incident_window") or {}
    incident_metrics = incident_window.get("metrics")
    if priority_metrics and isinstance(incident_metrics, dict):
        incident_window["metrics"] = {
            name: value
            for name, value in incident_metrics.items()
            if name in priority_metrics
        }
        _append_drop(dropped, "extra_incident_window_metrics")

    for event in root.get("events") or []:
        if event.get("affected_metrics"):
            event["affected_metrics"] = event["affected_metrics"][:5]
        if event.get("evidence"):
            event["evidence"] = event["evidence"][:5]
    _append_drop(dropped, "extra_event_evidence")

    graph = root.get("correlation_graph") or {}
    if graph.get("root_candidates"):
        graph["root_candidates"] = graph["root_candidates"][:3]
        _append_drop(dropped, "extra_root_candidates")

    if approx_tokens(root) <= token_budget:
        return

    if "shape_segments" in root:
        root["shape_segments"] = {
            name: {"unit": value.get("unit"), "segments": value.get("segments", [])[:5]}
            for name, value in root["shape_segments"].items()
        }
        _append_drop(dropped, "extra_shape_segments")


def _compact_for_ascii_chart(root: dict[str, Any]) -> None:
    compression = root.setdefault("compression", {})
    dropped = compression.setdefault("dropped", [])
    if root.get("metric_groups"):
        root["metric_groups"] = {}
        _append_drop(dropped, "metric_groups")
    if root.get("correlations"):
        affected_metrics = _event_affected_metrics(root)
        root["correlations"] = [
            item
            for item in root.get("correlations", [])
            if item.get("relation") != "weak" and _correlation_touches_any(item, affected_metrics)
        ][:3]
        _append_drop(dropped, "weak_correlations")


def _compact_for_hex_shape(root: dict[str, Any]) -> None:
    compression = root.setdefault("compression", {})
    dropped = compression.setdefault("dropped", [])
    if root.get("metric_groups"):
        root["metric_groups"] = {}
        _append_drop(dropped, "metric_groups")
    if root.get("correlations"):
        affected_metrics = _event_affected_metrics(root)
        root["correlations"] = [
            item
            for item in root.get("correlations", [])
            if item.get("relation") != "weak" and _correlation_touches_any(item, affected_metrics)
        ][:3]
        _append_drop(dropped, "weak_correlations")


def _compact_for_token_budget_hex_hybrid(root: dict[str, Any], limit: int = 6) -> None:
    compression = root.setdefault("compression", {})
    dropped = compression.setdefault("dropped", [])
    hex_shapes = root.get("hex_shapes") or {}
    metrics = hex_shapes.get("metrics")
    if not isinstance(metrics, dict):
        return

    priority_keys = _priority_hex_shape_keys(root)
    selected: dict[str, Any] = {}
    for key in priority_keys:
        if key in metrics and key not in selected:
            selected[key] = metrics[key]
        if len(selected) >= limit:
            break

    for key, value in metrics.items():
        if len(selected) >= limit:
            break
        if "^" in str(value.get("anom")) and key not in selected:
            selected[key] = value

    if selected and len(selected) < len(metrics):
        hex_shapes["metrics"] = selected
        _append_drop(dropped, "extra_hex_shapes")


def _priority_hex_shape_keys(root: dict[str, Any]) -> list[str]:
    names: list[str] = []
    top_offenders = root.get("top_offenders") or {}
    for rows in top_offenders.values():
        for row in rows[:1]:
            _append_unique(names, _short_metric_name(str(row.get("metric") or "")))

    for event in root.get("events") or []:
        affected = [str(name) for name in (event.get("affected_metrics") or [])]
        for marker in ("queue", "latency", "timeout", "error", "cache", "retry", "cpu"):
            for name in affected:
                if marker in name.lower():
                    _append_unique(names, _short_metric_name(name))

    graph = root.get("correlation_graph") or {}
    for name in graph.get("root_candidates") or []:
        _append_unique(names, _short_metric_name(str(name)))
    for edge in graph.get("edges") or []:
        _append_unique(names, _short_metric_name(str(edge.get("from") or "")))
        _append_unique(names, _short_metric_name(str(edge.get("to") or "")))
    return names


def _event_affected_metrics(root: dict[str, Any]) -> set[str]:
    affected: set[str] = set()
    for event in root.get("events") or []:
        affected.update(event.get("affected_metrics") or [])
    return affected


def _correlation_touches_any(item: dict[str, Any], metric_names: set[str]) -> bool:
    if not metric_names:
        return True
    return any(name in metric_names for name in (item.get("metrics") or []))


def _hex_shape(series: Series, metric: dict[str, Any], width: int) -> dict[str, Any]:
    points = sorted(series.points, key=lambda point: point.timestamp)
    values = [point.value for point in points]
    low = min(values)
    high = max(values)
    buckets = _chart_buckets(points, width)
    bucket_values = [sum(point.value for point in bucket) / len(bucket) for bucket in buckets]
    anomaly_buckets = [
        _bucket_has_anomaly(bucket, metric.get("anomalies") or [])
        for bucket in buckets
    ]
    peak_bucket = max(range(len(bucket_values)), key=lambda index: bucket_values[index])
    output: dict[str, Any] = {
        "scale": [round_number(low), round_number(high)],
        "hex": "".join(HEX_ALPHABET[_quantize(value, low, high, len(HEX_ALPHABET))] for value in bucket_values),
        "anom": _rle_mask("".join("^" if value else "." for value in anomaly_buckets)),
        "hint": (metric.get("summary") or {}).get("trend", "unknown"),
        "peak_bucket": peak_bucket,
    }
    if series.unit:
        output["unit"] = series.unit
    if series.labels:
        output["labels"] = _short_labels(series.labels)
    return output


def _ascii_chart(series: Series, metric: dict[str, Any], width: int) -> dict[str, Any]:
    points = sorted(series.points, key=lambda point: point.timestamp)
    values = [point.value for point in points]
    low = min(values)
    high = max(values)
    buckets = _chart_buckets(points, width)
    bucket_values = [sum(point.value for point in bucket) / len(bucket) for bucket in buckets]
    anomaly_buckets = [
        _bucket_has_anomaly(bucket, metric.get("anomalies") or [])
        for bucket in buckets
    ]

    output: dict[str, Any] = {
        "unit": series.unit,
        "range": f"{format_time(points[0].timestamp)}-{format_time(points[-1].timestamp)}",
        "min": round_number(low),
        "max": round_number(high),
        "latest": round_number(values[-1]),
        "plot": _plot_lines(points, bucket_values, anomaly_buckets, low, high),
        "legend": "o=normal *=anomaly left=start right=end",
    }
    if series.labels:
        output["labels"] = series.labels
    return output


def _chart_buckets(points: list[Any], width: int) -> list[list[Any]]:
    if len(points) <= width:
        return [[point] for point in points]
    buckets = []
    for index in range(width):
        start = math.floor(index * len(points) / width)
        end = math.floor((index + 1) * len(points) / width)
        if end <= start:
            end = start + 1
        buckets.append(points[start:end])
    return buckets


def _plot_lines(
    points: list[Any],
    values: list[float],
    anomaly_buckets: list[bool],
    low: float,
    high: float,
    height: int = ASCII_CHART_HEIGHT,
) -> list[str]:
    grid = [[" " for _ in values] for _ in range(height)]
    for column, value in enumerate(values):
        row = _value_row(value, low, high, height)
        grid[row][column] = "*" if anomaly_buckets[column] else "o"

    lines = []
    for row, cells in enumerate(grid):
        label = _axis_label(row, height, low, high)
        lines.append(f"{label:>8} |{''.join(cells)}")
    lines.append(f"{'':>8} +{'-' * len(values)}")
    lines.append(f"{'':>9}{format_time(points[0].timestamp)}{' ' * max(1, len(values) - 10)}{format_time(points[-1].timestamp)}")
    return lines


def _value_row(value: float, low: float, high: float, height: int) -> int:
    if height <= 1 or high == low:
        return 0
    position = (value - low) / (high - low)
    row_from_bottom = round(position * (height - 1))
    return max(0, min(height - 1, (height - 1) - row_from_bottom))


def _axis_label(row: int, height: int, low: float, high: float) -> str:
    if height <= 1:
        return str(round_number(high))
    value = high - ((high - low) * row / (height - 1))
    return str(round_number(value))


def _quantize(value: float, low: float, high: float, levels: int) -> int:
    if levels <= 1 or high == low:
        return 0
    position = (value - low) / (high - low)
    return max(0, min(levels - 1, round(position * (levels - 1))))


def _rle_mask(mask: str) -> str:
    if not mask:
        return ""
    output = []
    current = mask[0]
    count = 1
    for char in mask[1:]:
        if char == current:
            count += 1
        else:
            output.append(current if count == 1 else f"{current}{count}")
            current = char
            count = 1
    output.append(current if count == 1 else f"{current}{count}")
    return "".join(output)


def _short_metric_key(series: Series) -> str:
    return _short_metric_name(series.name)


def _short_metric_name(name: str) -> str:
    replacements = {
        "provider_model_route_latency_p95_ms": "prov_lat_p95",
        "provider_latency_p95_ms": "prov_lat_p95",
        "latency_p95_ms": "lat_p95",
        "timeout_rate_pct": "timeout",
        "error_rate_pct": "errors",
        "cache_hit_rate_pct": "cache_hit",
        "queue_depth": "queue",
        "worker_cpu_pct": "cpu",
        "retry_rate_pct": "retry",
    }
    for old, new in replacements.items():
        name = name.replace(old, new)
    return name


def _short_labels(labels: dict[str, str]) -> dict[str, str]:
    keys = {
        "provider": "p",
        "model": "m",
        "route": "r",
        "region": "g",
        "pod": "pod",
    }
    return {keys.get(key, key): value for key, value in labels.items()}


def _bucket_has_anomaly(bucket: list[Any], anomalies: list[dict[str, Any]]) -> bool:
    ranges = []
    for anomaly in anomalies:
        raw_range = str(anomaly.get("range") or "")
        if "-" not in raw_range:
            continue
        ranges.append(_range_minutes(raw_range))
    if not ranges:
        return False
    for point in bucket:
        minute = _time_minutes(format_time(point.timestamp))
        if any(start <= minute <= end for start, end in ranges):
            return True
    return False


def _important_metrics(root: dict[str, Any]) -> set[str]:
    important: set[str] = set()
    for event in root.get("events") or []:
        important.update(event.get("affected_metrics") or [])
    top_offenders = root.get("top_offenders") or {}
    for rows in top_offenders.values():
        for row in rows[:1]:
            if row.get("metric"):
                important.add(row["metric"])
    graph = root.get("correlation_graph") or {}
    for edge in graph.get("edges") or []:
        important.add(edge.get("from"))
        important.add(edge.get("to"))
    return {item for item in important if item}


def _priority_metric_names(root: dict[str, Any], limit: int) -> list[str]:
    names: list[str] = []
    top_offenders = root.get("top_offenders") or {}
    for rows in top_offenders.values():
        for row in rows[:1]:
            _append_unique(names, row.get("metric"))

    for event in root.get("events") or []:
        affected = event.get("affected_metrics") or []
        for marker in ("latency", "timeout", "error", "queue", "retry"):
            for name in affected:
                if marker in str(name).lower():
                    _append_unique(names, name)
        for name in affected:
            _append_unique(names, name)

    graph = root.get("correlation_graph") or {}
    for name in graph.get("root_candidates") or []:
        _append_unique(names, name)
    for edge in graph.get("edges") or []:
        _append_unique(names, edge.get("from"))
        _append_unique(names, edge.get("to"))
    return names[:limit]


def _append_unique(values: list[str], value: Any) -> None:
    if value and value not in values:
        values.append(value)


def _append_drop(dropped: list[str], value: str) -> None:
    if value not in dropped:
        dropped.append(value)


def _retained_sample_count(root: dict[str, Any]) -> int:
    count = 0
    for group in (root.get("metric_groups") or {}).values():
        for metric in group.values():
            for values in (metric.get("samples") or {}).values():
                count += len(values)
    return count


def _group_overlapping_anomalies(anomalies: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    groups: list[list[dict[str, Any]]] = []
    for anomaly in sorted(anomalies, key=lambda item: str(item.get("range"))):
        placed = False
        for group in groups:
            if _ranges_overlap(str(group[0].get("range")), str(anomaly.get("range"))):
                group.append(anomaly)
                placed = True
                break
        if not placed:
            groups.append([anomaly])
    return groups


def _ranges_overlap(left: str, right: str) -> bool:
    left_start, left_end = _range_minutes(left)
    right_start, right_end = _range_minutes(right)
    return left_start <= right_end and right_start <= left_end


def _range_minutes(raw_range: str) -> tuple[int, int]:
    start, end = raw_range.split("-", 1)
    return _time_minutes(start), _time_minutes(end)


def _time_minutes(value: str) -> int:
    hour, minute = value.split(":", 1)
    return (int(hour) * 60) + int(minute)


def _merged_range(ranges: list[str]) -> str:
    minutes = [_range_minutes(item) for item in ranges]
    start = min(item[0] for item in minutes)
    end = max(item[1] for item in minutes)
    return f"{start // 60:02d}:{start % 60:02d}-{end // 60:02d}:{end % 60:02d}"


def _event_type(metrics: list[str]) -> str:
    joined = " ".join(metrics).lower()
    if "latency" in joined and "timeout" in joined:
        return "latency_timeout_spike"
    if "latency" in joined:
        return "latency_spike"
    if "error" in joined or "timeout" in joined:
        return "reliability_spike"
    return "metric_anomaly"


def _appears_recovered(series_list: list[Series], metric_names: list[str]) -> bool:
    by_name = {series.name: series for series in series_list}
    recovered = []
    for name in metric_names:
        series = by_name.get(name)
        if series is None or len(series.points) < 10:
            continue
        values = [point.value for point in series.points]
        baseline = percentile(values[:30], 50)
        latest = sum(values[-5:]) / 5
        recovered.append(abs(_percent_change(baseline, latest)) < 30)
    return bool(recovered) and all(recovered)


def _shape_segments(points: list[Any]) -> list[dict[str, Any]]:
    if not points:
        return []
    values = [point.value for point in points]
    baseline = percentile(values[: max(3, len(values) // 2)], 50)
    states = []
    for point in points:
        change = _percent_change(baseline, point.value)
        if change > 50:
            state = "sudden_spike"
        elif change < -50:
            state = "sudden_drop"
        elif abs(change) > 20:
            state = "recovery" if point.value > baseline else "linear_decrease"
        else:
            state = "stable"
        states.append(state)

    segments = []
    start_index = 0
    for index in range(1, len(points) + 1):
        if index == len(points) or states[index] != states[start_index]:
            segment_points = points[start_index:index]
            segment_values = [point.value for point in segment_points]
            segments.append(
                {
                    "range": f"{format_time(segment_points[0].timestamp)}-{format_time(segment_points[-1].timestamp)}",
                    "shape": states[start_index],
                    "from": round_number(segment_values[0]),
                    "to": round_number(segment_values[-1]),
                    "avg": round_number(sum(segment_values) / len(segment_values)),
                }
            )
            start_index = index
    return _merge_short_stable_segments(segments)


def _merge_short_stable_segments(segments: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if len(segments) <= 1:
        return segments
    return [
        segment
        for segment in segments
        if not (segment["shape"] == "stable" and segment["range"].split("-")[0] == segment["range"].split("-")[1])
    ]


def _incident_indexes(series_list: list[Series], anomalies: list[dict[str, Any]]) -> tuple[int, int]:
    if not series_list or not anomalies:
        return (0, max(0, len(series_list[0].points) - 1))
    by_time = {format_time(point.timestamp): index for index, point in enumerate(series_list[0].points)}
    starts = []
    ends = []
    for anomaly in anomalies:
        raw_range = str(anomaly.get("range") or "")
        if "-" not in raw_range:
            continue
        start, end = raw_range.split("-", 1)
        if start in by_time:
            starts.append(by_time[start])
        if end in by_time:
            ends.append(by_time[end])
    if not starts or not ends:
        return (0, max(0, len(series_list[0].points) - 1))
    return (min(starts), max(ends))


def _index_range_to_time(series_list: list[Series], index_range: tuple[int, int]) -> str:
    if not series_list:
        return ""
    points = series_list[0].points
    return f"{format_time(points[index_range[0]].timestamp)}-{format_time(points[index_range[1]].timestamp)}"


def _window_stats(points: list[Any]) -> dict[str, Any]:
    if not points:
        return {"count": 0}
    values = [point.value for point in points]
    return {
        "range": f"{format_time(points[0].timestamp)}-{format_time(points[-1].timestamp)}",
        "count": len(points),
        "avg": round_number(sum(values) / len(values)),
        "min": round_number(min(values)),
        "max": round_number(max(values)),
        "p95": round_number(percentile(values, 95)),
    }


def _best_lagged_correlation(left: Series, right: Series, max_lag_points: int) -> dict[str, Any] | None:
    best: dict[str, Any] | None = None
    left_values = [point.value for point in left.points]
    right_values = [point.value for point in right.points]
    for lag in range(-max_lag_points, max_lag_points + 1):
        if lag < 0:
            aligned_left = left_values[-lag:]
            aligned_right = right_values[:lag]
        elif lag > 0:
            aligned_left = left_values[:-lag]
            aligned_right = right_values[lag:]
        else:
            aligned_left = left_values
            aligned_right = right_values
        if len(aligned_left) < 3 or len(aligned_right) < 3:
            continue
        score = _pearson(aligned_left, aligned_right)
        if score is None:
            continue
        if best is None or abs(score) > abs(float(best["score"])):
            best = {"score": score, "lag_points": lag}
    return best


def _has_incident_signal(series: Series) -> bool:
    values = [point.value for point in series.points]
    if not values:
        return False
    baseline = percentile(values, 50)
    max_change = max(abs(_percent_change(baseline, value)) for value in values)
    return max_change >= 50


def _pearson(left: list[float], right: list[float]) -> float | None:
    left_mean = sum(left) / len(left)
    right_mean = sum(right) / len(right)
    left_deltas = [value - left_mean for value in left]
    right_deltas = [value - right_mean for value in right]
    numerator = sum(left_value * right_value for left_value, right_value in zip(left_deltas, right_deltas))
    denominator = math.sqrt(sum(value * value for value in left_deltas)) * math.sqrt(sum(value * value for value in right_deltas))
    if denominator == 0:
        return None
    return numerator / denominator


def _root_candidates(edges: list[dict[str, Any]]) -> list[str]:
    outgoing: dict[str, int] = {}
    incoming: dict[str, int] = {}
    for edge in edges:
        outgoing[edge["from"]] = outgoing.get(edge["from"], 0) + 1
        incoming[edge["to"]] = incoming.get(edge["to"], 0) + 1
    candidates = sorted(
        outgoing,
        key=lambda name: (outgoing[name] - incoming.get(name, 0), outgoing[name]),
        reverse=True,
    )
    return candidates[:5]


def _percent_change(previous: float, current: float) -> float:
    if previous == 0:
        return 0.0 if current == 0 else math.inf
    return ((current - previous) / abs(previous)) * 100
