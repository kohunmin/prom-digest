# Output Format

The top-level key is `llm_metric_snapshot`.

## Sections

- `version`: snapshot schema version.
- `generated_at`: UTC generation timestamp.
- `scope`: service, environment, time window, step, and source.
- `executive_summary`: concise incident-level summary.
- `metric_groups`: compressed metric output grouped by domain.
- `correlations`: Pearson correlation summaries between aligned metric series.
- `compression`: strategy metadata, raw point count, retained samples, and approximate output tokens.
- `events`: cross-metric anomaly events when using `event_first`, `hybrid`, or `token_budget_hybrid`.
- `shape_segments`: per-metric trend segments when using `piecewise_shape`.
- `incident_window`: before/during/after metric comparison when using `before_during_after`, `hybrid`, or `token_budget_hybrid`.
- `top_offenders`: high-cardinality label offenders when using `top_k_offender`, `hybrid`, or `token_budget_hybrid`.
- `correlation_graph`: lagged relationship graph when using `correlation_graph_lag`, `hybrid`, or `token_budget_hybrid`.
- `recommended_next_queries`: follow-up PromQL from config.

## Metric Summary

Each metric contains:

- `unit`
- `labels`
- `summary`
- `anomalies`
- `samples`
- `interpretation_hint`

`summary.current` and `summary.previous` compare the latest 20% of the window with the preceding 20% of the window. `summary.latest` is the latest raw sample value.

## Trend Enum

- `flat`
- `increasing`
- `decreasing`
- `spike`
- `drop`
- `volatile`
- `spike_then_recovery`
- `degraded`
- `recovering`

## Hybrid Example

```yaml
llm_metric_snapshot:
  compression:
    strategy: hybrid
    raw_points: 7200
    retained_sample_points: 120
    point_reduction_ratio: 60
    approx_output_tokens: 3800
  events:
    - type: latency_timeout_spike
      range: "12:57-13:04"
      severity: high
      affected_metrics:
        - latency_p95_ms
        - timeout_rate_pct
      status: recovered
  incident_window:
    range: "12:57-13:04"
    metrics:
      latency_p95_ms:
        before:
          avg: 980
        during:
          max: 6420
        after:
          avg: 1300
  top_offenders:
    provider_latency_p95_ms:
      - provider: openai
        peak: 6600
        contribution_pct: 71
  correlation_graph:
    root_candidates:
      - provider_latency_p95_ms{provider="openai"}
    edges:
      - from: provider_latency_p95_ms{provider="openai"}
        to: latency_p95_ms
        score: 0.981
        lag: 1m
        relation: positive
```
