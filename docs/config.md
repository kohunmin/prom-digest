# Configuration

prom-digest reads YAML config.

## Minimal Config

```yaml
prometheus:
  base_url: "http://localhost:9090"
  timeout: "10s"

scope:
  service: "llm-gateway"
  env: "prod"

window:
  range: "1h"
  step: "1m"

compression:
  strategy: hybrid
  token_budget: 4000

queries:
  - name: latency_p95_ms
    group: latency
    unit: ms
    promql: 'histogram_quantile(0.95, sum(rate(http_request_duration_seconds_bucket{service="$service"}[5m])) by (le)) * 1000'
```

## Scope Substitution

Any `scope` key can be referenced in PromQL with `$key`.

Example:

```yaml
scope:
  service: llm-gateway
```

```promql
sum(rate(http_requests_total{service="$service"}[1m]))
```

## Authentication

When Prometheus sits behind an auth proxy or gateway, configure credentials under
`prometheus.auth`. Secrets support `${ENV_VAR}` expansion so tokens never need to live
in the config file.

Bearer token:

```yaml
prometheus:
  base_url: "https://prometheus.internal"
  auth:
    bearer_token: "${PROM_TOKEN}"
```

Basic auth:

```yaml
prometheus:
  auth:
    basic:
      username: "alice"
      password: "${PROM_PASSWORD}"
```

Arbitrary headers (e.g. Cortex/Mimir multi-tenancy):

```yaml
prometheus:
  auth:
    headers:
      X-Scope-OrgID: "tenant-a"
```

`bearer_token` and `basic` are mutually exclusive. `headers` can be combined with either.
A referenced environment variable that is unset raises a config error at load time.

## Profiles

Profiles group reusable query sets:

```yaml
profile: llm_service
profiles:
  llm_service:
    queries:
      latency:
        - name: first_token_p95_ms
          promql: '...'
          unit: ms
```

Use a different profile at runtime:

```bash
prom-digest snapshot --config examples/profiles.yaml --profile llm_service
```

## Compression

Compression can be configured in YAML or overridden from the CLI.

```yaml
compression:
  strategy: hybrid
  token_budget: 4000
```

Supported strategies:

- `metric_snapshot`: stable default summary schema.
- `event_first`: cross-metric anomaly events.
- `piecewise_shape`: per-metric shape segments.
- `before_during_after`: incident impact windows.
- `top_k_offender`: high-cardinality label offender summary.
- `correlation_graph_lag`: lagged metric relationship graph.
- `hybrid`: metric snapshot plus all higher-level LLM sections.
- `token_budget_hybrid`: hybrid output with pruning for approximate token budget.

CLI override:

```bash
prom-digest snapshot \
  --config examples/llm-gateway.yaml \
  --compression hybrid \
  --token-budget 4000
```
