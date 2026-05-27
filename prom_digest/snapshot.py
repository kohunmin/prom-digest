from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from .compressor import compress_series, group_compressed_metrics
from .config import RuntimeConfig
from .correlation import correlations
from .duration import parse_duration_timedelta
from .models import Series
from .prometheus import PrometheusClient, series_from_query_result
from .strategies import apply_strategy_sections


def collect_snapshot(config: RuntimeConfig, now: datetime | None = None) -> dict[str, Any]:
    end = now or datetime.now(timezone.utc)
    if end.tzinfo is None:
        end = end.replace(tzinfo=timezone.utc)
    start = end - parse_duration_timedelta(config.window)

    client = PrometheusClient(
        config.prometheus_base_url,
        config.timeout_seconds,
        headers=config.prometheus_headers,
    )
    all_series: list[Series] = []
    for query in config.queries:
        payload = client.query_range(query.promql, start.timestamp(), end.timestamp(), config.step)
        all_series.extend(series_from_query_result(query, payload))

    return build_snapshot(config, all_series, start, end)


def build_snapshot(
    config: RuntimeConfig,
    series_list: list[Series],
    start: datetime,
    end: datetime,
    source: str = "prometheus",
) -> dict[str, Any]:
    compressed = {
        series.name: compress_series(series, config.anomaly_rules)
        for series in series_list
    }
    metric_groups = group_compressed_metrics(compressed, series_list)
    correlation_summary = correlations(series_list)
    executive_summary = summarize_snapshot(compressed, correlation_summary)

    root = {
        "version": "0.1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "scope": {
            **config.scope,
            "time_window": f"{start.isoformat()} - {end.isoformat()}",
            "interval": config.step,
            "source": source,
        },
        "executive_summary": executive_summary,
        "metric_groups": metric_groups,
        "correlations": correlation_summary,
        "recommended_next_queries": config.recommended_next_queries,
    }
    apply_strategy_sections(
        root,
        series_list,
        compressed,
        config.compression_strategy,
        config.anomaly_rules,
        config.token_budget,
    )
    return {"llm_metric_snapshot": root}


def summarize_snapshot(metrics: dict[str, dict[str, Any]], correlation_summary: list[dict[str, Any]]) -> dict[str, Any]:
    anomaly_metrics: list[tuple[str, dict[str, Any], dict[str, Any]]] = []
    for name, metric in metrics.items():
        for anomaly in metric.get("anomalies") or []:
            anomaly_metrics.append((name, metric, anomaly))

    high_count = sum(1 for _, _, anomaly in anomaly_metrics if anomaly.get("severity") == "high")
    medium_count = sum(1 for _, _, anomaly in anomaly_metrics if anomaly.get("severity") == "medium")
    status = "degraded" if high_count else "warning" if medium_count else "healthy"

    if anomaly_metrics:
        top_names = _unique([name for name, _, _ in anomaly_metrics])[:3]
        main_issue = " and ".join(top_names) + " anomaly"
    else:
        main_issue = "no significant metric anomaly detected"

    impact = _impact(anomaly_metrics)
    likely_causes = _likely_causes(metrics, correlation_summary)

    return {
        "status": status,
        "main_issue": main_issue,
        "impact": impact,
        "likely_cause_candidates": likely_causes,
        "confidence": "medium" if anomaly_metrics else "low",
    }


def _impact(anomaly_metrics: list[tuple[str, dict[str, Any], dict[str, Any]]]) -> str:
    if not anomaly_metrics:
        return "metrics stayed within configured anomaly thresholds"
    pieces: list[str] = []
    for name, metric, anomaly in anomaly_metrics[:3]:
        summary = metric.get("summary") or {}
        change = summary.get("change_pct", anomaly.get("change_pct"))
        peak = anomaly.get("peak")
        pieces.append(f"{name} changed {change}% and peaked at {peak}")
    return "; ".join(pieces)


def _likely_causes(metrics: dict[str, dict[str, Any]], correlation_summary: list[dict[str, Any]]) -> list[str]:
    names = [name.lower() for name in metrics]
    candidates: list[str] = []
    if any("latency" in name for name in names) and any(("timeout" in name or "error" in name) for name in names):
        candidates.extend(["upstream timeout", "provider route degradation"])
    if any("rpm" in name or "traffic" in name or "requests" in name for name in names):
        for item in correlation_summary:
            joined = " ".join(item.get("metrics") or []).lower()
            if "latency" in joined and item.get("relation") == "strong_positive":
                candidates.append("traffic-linked saturation")
                break
    if not candidates:
        candidates.append("requires service-specific metric drilldown")
    return _unique(candidates)[:3]


def _unique(values: list[str]) -> list[str]:
    seen: set[str] = set()
    output: list[str] = []
    for value in values:
        if value in seen:
            continue
        seen.add(value)
        output.append(value)
    return output
