# PRD: LLM-friendly Prometheus Metric Compressor

## One-line Definition

prom-digest converts Prometheus and PromQL time-series data into compact diagnostic snapshots that LLMs can analyze quickly.

## Problem

Sending raw Prometheus range vectors to an LLM wastes tokens and hides the actual incident signal. A small incident investigation can easily include thousands of numbers:

- many metrics
- fixed-step range queries
- long time windows
- repeated normal samples

The tool should transform raw metrics into an LLM diagnostic snapshot containing summaries, trend shape, anomaly windows, representative samples, and metric correlations.

## Goals

Primary:

- Run PromQL range queries against the Prometheus HTTP API.
- Compress each time series into a structured metric summary.
- Extract anomaly windows using deterministic rules.
- Keep only representative normal, anomaly, and latest samples.
- Produce YAML and JSON output.

Secondary:

- Produce prompt-ready text for incident agents.
- Summarize likely metric relationships through correlation.
- Provide recommended next PromQL queries.
- Offer an API mode for bot and agent integration.

## MVP Scope

v0.1:

- Prometheus `/api/v1/query_range`
- YAML config
- summary statistics
- trend classification
- anomaly window extraction
- YAML/JSON output

v0.2:

- correlation summary
- prompt output
- profile templates
- Markdown reports

v0.3:

- API server
- Alertmanager webhook
- Slack/Discord templates
- MCP wrapper

## Output Shape

```yaml
llm_metric_snapshot:
  version: "0.1"
  scope:
    service: llm-gateway
    env: prod
    source: prometheus
  executive_summary:
    status: degraded
    main_issue: latency_p95_ms anomaly
  metric_groups:
    latency:
      latency_p95_ms:
        unit: ms
        summary:
          current: 4100
          previous: 2380
          change_pct: 72
          trend: spike_then_recovery
        anomalies:
          - range: "12:57-13:04"
            severity: high
            peak: 6420
        samples:
          normal: ["12:35=900", "12:50=980"]
          anomaly: ["12:59=5800", "13:01=6420"]
          latest: ["13:28=1300", "13:29=1150"]
  correlations:
    - metrics: ["latency_p95_ms", "timeout_rate_pct"]
      relation: strong_positive
      score: 0.86
```

