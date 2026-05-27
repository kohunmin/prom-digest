from __future__ import annotations

import json
import math
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from typing import Any

import yaml

from .compressor import compress_series, detect_anomalies, format_time, percentile, round_number
from .correlation import correlations
from .models import Point, QuerySpec, RuntimeConfig, Series
from .snapshot import build_snapshot


@dataclass(frozen=True)
class EvaluationFixture:
    name: str
    config: RuntimeConfig
    series: list[Series]
    start: datetime
    end: datetime
    ground_truth: dict[str, Any]


DEMO_FIXTURES = ("llm-gateway", "complex-llm-gateway")


METHOD_META = {
    "raw_prometheus": {
        "complexity": "low",
        "best_for": "forensic replay",
        "weakness": "too many tokens; weak incident structure",
    },
    "metric_snapshot": {
        "complexity": "medium",
        "best_for": "default LLM incident context",
        "weakness": "metric-local view can hide cross-metric event shape",
    },
    "event_first": {
        "complexity": "medium",
        "best_for": "incident summaries and timelines",
        "weakness": "less useful when no clear anomaly window exists",
    },
    "piecewise_shape": {
        "complexity": "medium",
        "best_for": "trend reasoning and recovery analysis",
        "weakness": "segment quality depends on threshold tuning",
    },
    "before_during_after": {
        "complexity": "low",
        "best_for": "impact and recovery comparisons",
        "weakness": "requires a reliable incident window",
    },
    "top_k_offender": {
        "complexity": "medium",
        "best_for": "high-cardinality label drilldowns",
        "weakness": "needs grouped metrics by provider, route, pod, model, or region",
    },
    "correlation_graph_lag": {
        "complexity": "high",
        "best_for": "RCA candidate ordering",
        "weakness": "correlation is not causation; lag can be noisy",
    },
    "ascii_chart": {
        "complexity": "low",
        "best_for": "human scanning and shape-aware LLM prompts",
        "weakness": "coarse quantization can hide exact magnitudes",
    },
    "hex_shape": {
        "complexity": "medium",
        "best_for": "cheap broad metric-shape context",
        "weakness": "requires legend; weaker for direct RCA than structured summaries",
    },
    "hybrid": {
        "complexity": "high",
        "best_for": "complete incident snapshots for LLMs",
        "weakness": "larger than focused single-purpose views",
    },
    "token_budget_hybrid": {
        "complexity": "high",
        "best_for": "agent tools with strict context budgets",
        "weakness": "may drop low-severity evidence that later matters",
    },
    "token_budget_hex_hybrid": {
        "complexity": "high",
        "best_for": "agent tools needing RCA structure plus broad metric shape",
        "weakness": "hex shape is less human-readable than charts",
    },
}


def synthetic_llm_gateway_fixture() -> EvaluationFixture:
    start = datetime(2026, 5, 26, 12, 30, tzinfo=timezone.utc)
    point_count = 60

    latency = _series_values(
        point_count,
        baseline=980,
        jitter=22,
        spike={26: 3200, 27: 5800, 28: 6420, 29: 6200, 30: 5400, 31: 3600, 32: 2200, 33: 1500},
        tail={34: 1450, 35: 1380, 36: 1300, 37: 1240, 38: 1180},
    )
    timeout = _series_values(
        point_count,
        baseline=0.7,
        jitter=0.05,
        spike={27: 3.4, 28: 7.7, 29: 9.2, 30: 8.1, 31: 5.0, 32: 2.5},
        tail={33: 1.6, 34: 1.2},
    )
    rpm = _series_values(point_count, baseline=1020, jitter=16)
    provider_openai = _series_values(
        point_count,
        baseline=900,
        jitter=18,
        spike={24: 2500, 25: 4100, 26: 6100, 27: 6600, 28: 6400, 29: 5200, 30: 3300, 31: 1700},
        tail={32: 1350, 33: 1180},
    )
    provider_anthropic = _series_values(point_count, baseline=1040, jitter=20)
    provider_google = _series_values(point_count, baseline=920, jitter=16)

    config = RuntimeConfig(
        prometheus_base_url="http://localhost:9090",
        timeout_seconds=10,
        scope={"service": "llm-gateway", "env": "prod"},
        window="1h",
        step="1m",
        queries=[
            QuerySpec(name="latency_p95_ms", promql="latency", unit="ms", group="latency"),
            QuerySpec(name="timeout_rate_pct", promql="timeout", unit="percent", group="reliability"),
            QuerySpec(name="rpm", promql="rpm", unit="rpm", group="traffic"),
            QuerySpec(name="provider_latency_p95_ms", promql="provider", unit="ms", group="latency"),
        ],
        anomaly_rules={"z_score_threshold": 3.0, "change_pct_threshold": 50, "min_duration_points": 3},
        recommended_next_queries=[
            {
                "name": "provider latency by route",
                "promql": "histogram_quantile(0.95, sum(rate(llm_provider_latency_seconds_bucket[5m])) by (provider, route, le))",
            }
        ],
    )
    series = [
        _make_series("latency_p95_ms", "latency_p95_ms", "latency", "ms", {}, start, latency),
        _make_series("timeout_rate_pct", "timeout_rate_pct", "reliability", "percent", {}, start, timeout),
        _make_series("rpm", "rpm", "traffic", "rpm", {}, start, rpm),
        _make_series(
            'provider_latency_p95_ms{provider="openai"}',
            "provider_latency_p95_ms",
            "latency",
            "ms",
            {"provider": "openai"},
            start,
            provider_openai,
        ),
        _make_series(
            'provider_latency_p95_ms{provider="anthropic"}',
            "provider_latency_p95_ms",
            "latency",
            "ms",
            {"provider": "anthropic"},
            start,
            provider_anthropic,
        ),
        _make_series(
            'provider_latency_p95_ms{provider="google"}',
            "provider_latency_p95_ms",
            "latency",
            "ms",
            {"provider": "google"},
            start,
            provider_google,
        ),
    ]

    return EvaluationFixture(
        name="synthetic_llm_gateway_incident",
        config=config,
        series=series,
        start=start,
        end=start + timedelta(minutes=point_count - 1),
        ground_truth={
            "anomaly_metrics": ["latency_p95_ms", "timeout_rate_pct", 'provider_latency_p95_ms{provider="openai"}'],
            "root_candidate": 'provider_latency_p95_ms{provider="openai"}',
            "stable_metric": "rpm",
            "provider": "openai",
            "incident_range": "12:56-13:02",
        },
    )


def complex_llm_gateway_fixture() -> EvaluationFixture:
    start = datetime(2026, 5, 26, 10, 0, tzinfo=timezone.utc)
    point_count = 120
    primary_spike = _range_spike(50, [1800, 2600, 4200, 7600, 9100, 9600, 8800, 7200, 5200, 3400, 2200])
    lagged_spike = _range_spike(55, [2.4, 4.8, 8.9, 13.5, 16.0, 14.2, 9.4, 5.8, 2.8])
    queue_spike = _range_spike(47, [120, 220, 420, 680, 930, 1100, 1180, 1040, 820, 610, 390, 190])
    cache_drop = _range_spike(53, [71, 58, 42, 29, 24, 27, 36, 48, 63, 75])

    config = RuntimeConfig(
        prometheus_base_url="http://localhost:9090",
        timeout_seconds=10,
        scope={"service": "llm-gateway", "env": "prod", "fixture": "complex"},
        window="2h",
        step="1m",
        queries=[
            QuerySpec(name="latency_p95_ms", promql="latency", unit="ms", group="latency"),
            QuerySpec(name="timeout_rate_pct", promql="timeout", unit="percent", group="reliability"),
            QuerySpec(name="error_rate_pct", promql="errors", unit="percent", group="reliability"),
            QuerySpec(name="queue_depth", promql="queue", unit="requests", group="saturation"),
            QuerySpec(name="cache_hit_rate_pct", promql="cache", unit="percent", group="cache"),
            QuerySpec(name="rpm", promql="rpm", unit="rpm", group="traffic"),
            QuerySpec(name="provider_model_route_latency_p95_ms", promql="provider", unit="ms", group="latency"),
        ],
        anomaly_rules={"z_score_threshold": 3.0, "change_pct_threshold": 45, "min_duration_points": 3},
        recommended_next_queries=[
            {
                "name": "provider latency by model and route",
                "promql": "histogram_quantile(0.95, sum(rate(llm_provider_latency_seconds_bucket[5m])) by (provider, model, route, le))",
            },
            {
                "name": "queue depth by worker pool",
                "promql": "max(llm_gateway_queue_depth) by (pool, priority)",
            },
        ],
    )
    series = [
        _make_series("latency_p95_ms", "latency_p95_ms", "latency", "ms", {}, start, _series_values(point_count, 840, 28, primary_spike)),
        _make_series("timeout_rate_pct", "timeout_rate_pct", "reliability", "percent", {}, start, _series_values(point_count, 0.6, 0.05, lagged_spike)),
        _make_series("error_rate_pct", "error_rate_pct", "reliability", "percent", {}, start, _series_values(point_count, 0.35, 0.04, _range_spike(56, [1.4, 2.2, 3.8, 5.6, 6.2, 5.1, 3.0, 1.5]))),
        _make_series("queue_depth", "queue_depth", "saturation", "requests", {}, start, _series_values(point_count, 48, 8, queue_spike)),
        _make_series("cache_hit_rate_pct", "cache_hit_rate_pct", "cache", "percent", {}, start, _series_values(point_count, 94, 1.2, cache_drop)),
        _make_series("rpm", "rpm", "traffic", "rpm", {}, start, _series_values(point_count, 1450, 24)),
        _make_series("retry_rate_pct", "retry_rate_pct", "reliability", "percent", {}, start, _series_values(point_count, 0.25, 0.03, _range_spike(57, [1.1, 2.9, 4.8, 5.4, 4.2, 2.0, 0.8]))),
        _make_series("worker_cpu_pct", "worker_cpu_pct", "saturation", "percent", {}, start, _series_values(point_count, 62, 5, _range_spike(52, [74, 81, 92, 97, 98, 95, 86, 76]))),
        _make_series(
            'provider_model_route_latency_p95_ms{provider="openai",model="gpt-4.1",route="/v1/chat"}',
            "provider_model_route_latency_p95_ms",
            "latency",
            "ms",
            {"provider": "openai", "model": "gpt-4.1", "route": "/v1/chat"},
            start,
            _series_values(point_count, 920, 24, _range_spike(48, [2400, 3900, 6800, 9400, 11100, 11600, 10200, 7800, 5100, 2600])),
        ),
        _make_series(
            'provider_model_route_latency_p95_ms{provider="openai",model="gpt-4o",route="/v1/chat"}',
            "provider_model_route_latency_p95_ms",
            "latency",
            "ms",
            {"provider": "openai", "model": "gpt-4o", "route": "/v1/chat"},
            start,
            _series_values(point_count, 780, 18, _range_spike(53, [1500, 2300, 3100, 3800, 3500, 2400, 1300])),
        ),
        _make_series(
            'provider_model_route_latency_p95_ms{provider="anthropic",model="claude-3.7",route="/v1/messages"}',
            "provider_model_route_latency_p95_ms",
            "latency",
            "ms",
            {"provider": "anthropic", "model": "claude-3.7", "route": "/v1/messages"},
            start,
            _series_values(point_count, 1020, 22),
        ),
        _make_series(
            'provider_model_route_latency_p95_ms{provider="google",model="gemini-2.5",route="/v1/generate"}',
            "provider_model_route_latency_p95_ms",
            "latency",
            "ms",
            {"provider": "google", "model": "gemini-2.5", "route": "/v1/generate"},
            start,
            _series_values(point_count, 860, 20),
        ),
    ]

    return EvaluationFixture(
        name="complex_llm_gateway_incident",
        config=config,
        series=series,
        start=start,
        end=start + timedelta(minutes=point_count - 1),
        ground_truth={
            "anomaly_metrics": [
                "latency_p95_ms",
                "timeout_rate_pct",
                "queue_depth",
                'provider_model_route_latency_p95_ms{provider="openai",model="gpt-4.1",route="/v1/chat"}',
            ],
            "root_candidate": 'provider_model_route_latency_p95_ms{provider="openai",model="gpt-4.1",route="/v1/chat"}',
            "stable_metric": "rpm",
            "provider": "openai",
            "incident_range": "10:48-11:04",
        },
    )


def fixture_by_name(name: str | None) -> EvaluationFixture:
    normalized = (name or "llm-gateway").strip().lower().replace("_", "-")
    if normalized == "llm-gateway":
        return synthetic_llm_gateway_fixture()
    if normalized in {"complex", "complex-llm-gateway"}:
        return complex_llm_gateway_fixture()
    supported = ", ".join(DEMO_FIXTURES)
    raise ValueError(f"unsupported fixture {name!r}; supported: {supported}")


def compare_compression_methods(token_budget: int = 1200, fixture_name: str | None = None) -> dict[str, Any]:
    fixture = fixture_by_name(fixture_name)
    outputs = build_method_outputs(fixture, token_budget=token_budget)
    raw_payload = outputs["raw_prometheus"]
    raw_tokens = _approx_tokens(raw_payload)
    raw_points = _raw_point_count(fixture.series)

    results = []
    for name, payload in outputs.items():
        tokens = _approx_tokens(payload)
        results.append(
            {
                "method": name,
                "approx_tokens": tokens,
                "compression_ratio": round(raw_tokens / max(tokens, 1), 2),
                "retained_sample_strings": _count_sample_strings(payload),
                "anomaly_score": _anomaly_score(name, payload, fixture.ground_truth),
                "temporal_score": _temporal_score(name, payload),
                "rca_score": _rca_score(name, payload, fixture.ground_truth),
                "label_score": _label_score(name, payload, fixture.ground_truth),
                "complexity": METHOD_META[name]["complexity"],
                "best_for": METHOD_META[name]["best_for"],
                "weakness": METHOD_META[name]["weakness"],
            }
        )

    results.sort(key=lambda item: item["method"] != "raw_prometheus")
    return {
        "fixture": {
            "name": fixture.name,
            "series_count": len(fixture.series),
            "raw_points": raw_points,
            "window": f"{fixture.start.isoformat()} - {fixture.end.isoformat()}",
            "ground_truth": fixture.ground_truth,
        },
        "baseline": {
            "raw_approx_tokens": raw_tokens,
            "raw_points": raw_points,
        },
        "results": results,
        "recommendation": {
            "default": "token_budget_hybrid",
            "reason": "It preserves event timeline, before/during/after impact, top offender, and lagged RCA hints under a bounded context size.",
            "fallback": "metric_snapshot",
            "fallback_reason": "It is simpler and deterministic, and should remain the stable schema for integrations.",
        },
    }


def build_method_outputs(fixture: EvaluationFixture, token_budget: int = 1200) -> dict[str, Any]:
    return {
        "raw_prometheus": raw_prometheus_payload(fixture.series),
        "metric_snapshot": strategy_snapshot_payload(fixture, "metric_snapshot"),
        "event_first": event_first_payload(fixture.series, fixture.config),
        "piecewise_shape": piecewise_shape_payload(fixture.series),
        "before_during_after": before_during_after_payload(fixture.series, fixture.config),
        "top_k_offender": top_k_offender_payload(fixture.series),
        "correlation_graph_lag": correlation_graph_lag_payload(fixture.series),
        "ascii_chart": strategy_snapshot_payload(fixture, "ascii_chart"),
        "hex_shape": strategy_snapshot_payload(fixture, "hex_shape"),
        "hybrid": strategy_snapshot_payload(fixture, "hybrid"),
        "token_budget_hybrid": strategy_snapshot_payload(fixture, "token_budget_hybrid", token_budget),
        "token_budget_hex_hybrid": strategy_snapshot_payload(fixture, "token_budget_hex_hybrid", token_budget),
    }


def strategy_snapshot_payload(fixture: EvaluationFixture, strategy: str, token_budget: int | None = None) -> dict[str, Any]:
    config = replace(
        fixture.config,
        compression_strategy=strategy,
        token_budget=token_budget,
    )
    return build_snapshot(config, fixture.series, fixture.start, fixture.end)["llm_metric_snapshot"]


def raw_prometheus_payload(series: list[Series]) -> dict[str, Any]:
    return {
        "status": "success",
        "data": {
            "resultType": "matrix",
            "result": [
                {
                    "metric": {"__name__": item.query_name, **item.labels},
                    "values": [[point.timestamp, str(round_number(point.value))] for point in item.points],
                }
                for item in series
            ],
        },
    }


def event_first_payload(series: list[Series], config: RuntimeConfig) -> dict[str, Any]:
    metric_anomalies = []
    for item in series:
        compressed = compress_series(item, config.anomaly_rules)
        for anomaly in compressed.get("anomalies") or []:
            metric_anomalies.append({"metric": item.name, "group": item.group, **anomaly})

    events = []
    for group in _group_overlapping_anomalies(metric_anomalies):
        affected = [item["metric"] for item in group]
        severities = [item.get("severity", "medium") for item in group]
        peaks = {item["metric"]: item.get("peak") for item in group}
        events.append(
            {
                "type": _event_type(affected),
                "range": _merged_range([str(item["range"]) for item in group]),
                "severity": "high" if "high" in severities else "medium",
                "affected_metrics": affected,
                "evidence": [f"{item['metric']} peak={item.get('peak')} baseline={item.get('baseline')}" for item in group],
                "status": "recovered" if _appears_recovered(series, affected) else "active_or_degraded",
                "peaks": peaks,
            }
        )

    return {
        "compression": "event_first",
        "events": events,
        "summary": {
            "event_count": len(events),
            "primary_event": events[0]["type"] if events else "none",
        },
    }


def piecewise_shape_payload(series: list[Series]) -> dict[str, Any]:
    return {
        "compression": "piecewise_shape",
        "metrics": {
            item.name: {
                "unit": item.unit,
                "segments": _shape_segments(item.points),
            }
            for item in series
        },
    }


def before_during_after_payload(series: list[Series], config: RuntimeConfig) -> dict[str, Any]:
    all_anomalies = []
    for item in series:
        for anomaly in detect_anomalies(item.points, config.anomaly_rules):
            all_anomalies.append(anomaly)

    incident_range = _incident_indexes(series, all_anomalies)
    return {
        "compression": "before_during_after",
        "incident_window": _index_range_to_time(series, incident_range),
        "metrics": {
            item.name: {
                "unit": item.unit,
                "before": _window_stats(item.points[: incident_range[0]]),
                "during": _window_stats(item.points[incident_range[0] : incident_range[1] + 1]),
                "after": _window_stats(item.points[incident_range[1] + 1 :]),
            }
            for item in series
        },
    }


def top_k_offender_payload(series: list[Series], limit: int = 3) -> dict[str, Any]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for item in series:
        if not item.labels:
            continue
        values = [point.value for point in item.points]
        peak = max(values) if values else 0
        grouped.setdefault(item.query_name, []).append(
            {
                "metric": item.name,
                **item.labels,
                "peak": round_number(peak),
                "avg": round_number(sum(values) / len(values)) if values else 0,
                "p95": round_number(percentile(values, 95)),
            }
        )

    output = {}
    for query_name, rows in grouped.items():
        rows.sort(key=lambda row: float(row["peak"]), reverse=True)
        total_peak = sum(float(row["peak"]) for row in rows) or 1
        output[query_name] = [
            {**row, "contribution_pct": round_number((float(row["peak"]) / total_peak) * 100)}
            for row in rows[:limit]
        ]

    return {
        "compression": "top_k_offender",
        "top_offenders": output,
    }


def correlation_graph_lag_payload(series: list[Series], max_lag_points: int = 5) -> dict[str, Any]:
    edges = []
    for index, source in enumerate(series):
        for target in series[index + 1 :]:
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
    root_candidates = _root_candidates(edges)
    return {
        "compression": "correlation_graph_lag",
        "root_candidates": root_candidates,
        "edges": edges[:10],
    }


def format_comparison_report(comparison: dict[str, Any]) -> str:
    fixture = comparison["fixture"]
    baseline = comparison["baseline"]
    lines = [
        "# Compression Method Comparison",
        "",
        f"Dataset: `{fixture['name']}`",
        f"Raw points: `{fixture['raw_points']}`",
        f"Raw approx tokens: `{baseline['raw_approx_tokens']}`",
        "",
        "| Method | Tokens | Ratio | Anomaly | Temporal | RCA | Labels | Complexity | Best for |",
        "|---|---:|---:|---:|---:|---:|---:|---|---|",
    ]
    for row in comparison["results"]:
        lines.append(
            "| {method} | {approx_tokens} | {compression_ratio}x | {anomaly_score}/5 | {temporal_score}/5 | {rca_score}/5 | {label_score}/5 | {complexity} | {best_for} |".format(
                **row
            )
        )

    lines.extend(
        [
            "",
            "## Recommendation",
            "",
            f"Default: `{comparison['recommendation']['default']}`",
            "",
            comparison["recommendation"]["reason"],
            "",
            f"Fallback schema: `{comparison['recommendation']['fallback']}`",
            "",
            comparison["recommendation"]["fallback_reason"],
            "",
            "## Notes",
            "",
            "- Scores are deterministic heuristics over a synthetic incident fixture, not model-graded LLM quality.",
            "- `raw_prometheus` is included as the baseline; it has perfect replayability but poor LLM structure.",
            "- The best production shape is likely a hybrid: stable metric snapshot schema plus event-first, before/during/after, top-k offender, and lagged correlation sections.",
        ]
    )
    return "\n".join(lines) + "\n"


def format_comparison(comparison: dict[str, Any], output_format: str) -> str:
    if output_format == "json":
        return json.dumps(comparison, indent=2, ensure_ascii=False) + "\n"
    if output_format == "yaml":
        return yaml.safe_dump(comparison, sort_keys=False, allow_unicode=True)
    if output_format == "markdown":
        return format_comparison_report(comparison)
    raise ValueError(f"unsupported comparison format: {output_format}")


def _range_spike(start: int, values: list[float]) -> dict[int, float]:
    return {start + index: value for index, value in enumerate(values)}


def _series_values(
    count: int,
    baseline: float,
    jitter: float,
    spike: dict[int, float] | None = None,
    tail: dict[int, float] | None = None,
) -> list[float]:
    values = []
    spike = spike or {}
    tail = tail or {}
    for index in range(count):
        if index in spike:
            values.append(spike[index])
        elif index in tail:
            values.append(tail[index])
        else:
            offset = ((index % 7) - 3) / 3
            values.append(round(baseline + (offset * jitter), 3))
    return values


def _make_series(
    name: str,
    query_name: str,
    group: str,
    unit: str,
    labels: dict[str, str],
    start: datetime,
    values: list[float],
) -> Series:
    return Series(
        name=name,
        query_name=query_name,
        group=group,
        unit=unit,
        labels=labels,
        points=[Point((start + timedelta(minutes=index)).timestamp(), value) for index, value in enumerate(values)],
    )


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


def _appears_recovered(series: list[Series], metric_names: list[str]) -> bool:
    by_name = {item.name: item for item in series}
    recovered = []
    for name in metric_names:
        item = by_name.get(name)
        if item is None or len(item.points) < 10:
            continue
        values = [point.value for point in item.points]
        baseline = percentile(values[:30], 50)
        latest = sum(values[-5:]) / 5
        recovered.append(abs(_percent_change(baseline, latest)) < 30)
    return bool(recovered) and all(recovered)


def _shape_segments(points: list[Point]) -> list[dict[str, Any]]:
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
    return [segment for segment in segments if not (segment["shape"] == "stable" and segment["range"].split("-")[0] == segment["range"].split("-")[1])]


def _incident_indexes(series: list[Series], anomalies: list[dict[str, Any]]) -> tuple[int, int]:
    if not series or not anomalies:
        return (0, max(0, len(series[0].points) - 1))
    by_time = {format_time(point.timestamp): index for index, point in enumerate(series[0].points)}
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
        return (0, max(0, len(series[0].points) - 1))
    return (min(starts), max(ends))


def _index_range_to_time(series: list[Series], index_range: tuple[int, int]) -> str:
    if not series:
        return ""
    points = series[0].points
    return f"{format_time(points[index_range[0]].timestamp)}-{format_time(points[index_range[1]].timestamp)}"


def _window_stats(points: list[Point]) -> dict[str, Any]:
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
    candidates = sorted(outgoing, key=lambda name: (outgoing[name] - incoming.get(name, 0), outgoing[name]), reverse=True)
    return candidates[:5]


def _raw_point_count(series: list[Series]) -> int:
    return sum(len(item.points) for item in series)


def _approx_tokens(payload: Any) -> int:
    text = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return max(1, math.ceil(len(text) / 4))


def _count_sample_strings(payload: Any) -> int:
    if isinstance(payload, str):
        return 1 if "=" in payload and ":" in payload else 0
    if isinstance(payload, list):
        return sum(_count_sample_strings(item) for item in payload)
    if isinstance(payload, dict):
        return sum(_count_sample_strings(item) for item in payload.values())
    return 0


def _anomaly_score(name: str, payload: Any, ground_truth: dict[str, Any]) -> int:
    if name == "raw_prometheus":
        return 1
    text = _payload_text(payload)
    score = 0
    if "anomal" in text or "event" in text or "incident" in text:
        score += 1
    score += sum(1 for metric in ground_truth["anomaly_metrics"] if metric in text)
    return min(5, score)


def _temporal_score(name: str, payload: Any) -> int:
    if name == "raw_prometheus":
        return 1
    text = _payload_text(payload)
    score = 0
    for marker in ["range", "events", "before", "during", "after", "segments", "lag", "incident_window"]:
        if marker in text:
            score += 1
    if "metric_charts" in text or "plot" in text or "hex_shapes" in text:
        score += 1
    return min(5, score)


def _rca_score(name: str, payload: Any, ground_truth: dict[str, Any]) -> int:
    if name == "raw_prometheus":
        return 1
    text = _payload_text(payload)
    score = 0
    for marker in ["correlation", "root_candidates", "likely_cause", "lead", "provider", ground_truth["stable_metric"]]:
        if marker in text:
            score += 1
    return min(5, score)


def _label_score(name: str, payload: Any, ground_truth: dict[str, Any]) -> int:
    text = _payload_text(payload)
    score = 0
    if ground_truth["provider"] in text:
        score += 2
    if "top_offenders" in text:
        score += 2
    if "contribution" in text:
        score += 1
    return min(5, score)


def _payload_text(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True).replace('\\"', '"')


def _percent_change(previous: float, current: float) -> float:
    if previous == 0:
        return 0.0 if current == 0 else math.inf
    return ((current - previous) / abs(previous)) * 100
