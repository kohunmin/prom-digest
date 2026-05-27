from __future__ import annotations

import json
from typing import Any

import yaml


def format_snapshot(snapshot: dict[str, Any], output_format: str) -> str:
    normalized = output_format.lower()
    if normalized == "json":
        return json.dumps(snapshot, indent=2, ensure_ascii=False) + "\n"
    if normalized == "yaml":
        return yaml.safe_dump(snapshot, sort_keys=False, allow_unicode=True)
    if normalized == "prompt":
        return format_prompt(snapshot)
    raise ValueError(f"unsupported format: {output_format}")


def format_prompt(snapshot: dict[str, Any]) -> str:
    root = snapshot.get("llm_metric_snapshot") or snapshot
    scope = root.get("scope") or {}
    summary = root.get("executive_summary") or {}
    correlations = root.get("correlations") or []
    groups = root.get("metric_groups") or {}
    events = root.get("events") or []
    incident_window = root.get("incident_window") or {}
    top_offenders = root.get("top_offenders") or {}
    graph = root.get("correlation_graph") or {}
    charts = root.get("metric_charts") or {}
    hex_shapes = root.get("hex_shapes") or {}

    service = scope.get("service", "unknown-service")
    status = summary.get("status", "unknown")
    main_issue = summary.get("main_issue", "unknown")
    time_window = scope.get("time_window", "unknown")

    lines = [
        f"You are analyzing production metrics for {service}.",
        f"Status: {status}.",
        f"Main issue: {main_issue}.",
        f"Time window: {time_window}.",
        "Key evidence:",
    ]

    evidence = _evidence(groups, correlations, events, incident_window, top_offenders, graph, charts, hex_shapes)
    if evidence:
        for item in evidence:
            item_lines = item.splitlines()
            lines.append(f"- {item_lines[0]}")
            lines.extend(f"  {line}" for line in item_lines[1:])
    else:
        lines.append("- No significant anomaly was detected in the selected metric window.")

    next_queries = root.get("recommended_next_queries") or []
    if next_queries:
        lines.append("Recommended next PromQL:")
        for item in next_queries:
            name = item.get("name", "query")
            promql = item.get("promql", "")
            lines.append(f"- {name}: {promql}")

    lines.extend(
        [
            "Please produce:",
            "1. incident summary",
            "2. likely root causes",
            "3. next PromQL queries",
            "4. recommended actions",
        ]
    )
    return "\n".join(lines) + "\n"


def _evidence(
    groups: dict[str, Any],
    correlations: list[dict[str, Any]],
    events: list[dict[str, Any]] | None = None,
    incident_window: dict[str, Any] | None = None,
    top_offenders: dict[str, Any] | None = None,
    graph: dict[str, Any] | None = None,
    charts: dict[str, Any] | None = None,
    hex_shapes: dict[str, Any] | None = None,
) -> list[str]:
    evidence: list[str] = []
    for event in (events or [])[:3]:
        affected = ", ".join(event.get("affected_metrics") or [])
        evidence.append(f"event={event.get('type')} severity={event.get('severity')} range={event.get('range')} affected={affected}")
    if incident_window and incident_window.get("range"):
        evidence.append(f"incident_window={incident_window.get('range')}")
    for query_name, offenders in (top_offenders or {}).items():
        if offenders:
            offender = offenders[0]
            label_bits = ", ".join(f"{key}={value}" for key, value in offender.items() if key not in {"metric", "peak", "avg", "p95", "contribution_pct"})
            evidence.append(f"top_offender {query_name}: {label_bits} peak={offender.get('peak')} contribution={offender.get('contribution_pct')}%")
    for edge in (graph.get("edges") if graph else [])[:3]:
        evidence.append(f"lagged_edge {edge.get('from')} -> {edge.get('to')} score={edge.get('score')} lag={edge.get('lag')}")
    for name, chart in list((charts or {}).items())[:4]:
        plot = chart.get("plot") or []
        plot_text = "\n".join(plot)
        evidence.append(
            f"chart {name} range={chart.get('range')} scale={chart.get('min')}..{chart.get('max')}:\n{plot_text}"
        )
    hex_metrics = (hex_shapes or {}).get("metrics") or {}
    for name, shape in list(hex_metrics.items())[:6]:
        evidence.append(
            f"hex_shape {name} scale={shape.get('scale')} hex={shape.get('hex')} anom={shape.get('anom')} hint={shape.get('hint')}"
        )
    for metrics in groups.values():
        for name, metric in metrics.items():
            summary = metric.get("summary") or {}
            anomalies = metric.get("anomalies") or []
            if anomalies:
                top = anomalies[0]
                evidence.append(
                    f"{name} trend={summary.get('trend')} change={summary.get('change_pct')}% peak={top.get('peak')} during {top.get('range')}"
                )
            else:
                evidence.append(f"{name} trend={summary.get('trend')} change={summary.get('change_pct')}%")
    for item in correlations[:3]:
        metrics = " + ".join(item.get("metrics") or [])
        evidence.append(f"{metrics} correlation={item.get('score')} relation={item.get('relation')}")
    return evidence[:10]
