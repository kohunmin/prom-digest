# prom-digest

prom-digest converts Prometheus time-series metrics into compact, LLM-friendly diagnostic snapshots.

Instead of sending thousands of raw metric points to an LLM, prom-digest summarizes trends, anomalies, representative samples, and metric correlations into a structured YAML/JSON format optimized for AI incident analysis.

## Why

Raw Prometheus range vectors are expensive and awkward as LLM context. A one-hour incident window across many metrics can produce thousands of numeric samples, while the useful diagnostic signal is usually smaller:

- current vs previous behavior
- trend shape
- anomaly windows
- representative normal/anomaly/latest samples
- metric-to-metric correlations
- recommended follow-up PromQL

prom-digest is an LLM context compression layer for observability data.

## Requirements

- Python 3.10 or newer
- `pip`
- Prometheus HTTP API access for real snapshots
- No Prometheus required for the built-in demo fixtures

## Install

From a local checkout:

```bash
cd /path/to/prom_digest
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e .
```

Verify the CLI:

```bash
prom-digest --help
prom-digest snapshot --help
```

Run a demo snapshot without Prometheus:

```bash
prom-digest snapshot \
  --demo-fixture llm-gateway \
  --compression token_budget_hybrid \
  --format yaml
```

Run a more complex demo:

```bash
prom-digest prompt \
  --demo-fixture complex-llm-gateway \
  --compression token_budget_hex_hybrid
```

If you do not want to install the console script, run the package module directly:

```bash
python3 -B -m prom_digest snapshot \
  --demo-fixture llm-gateway \
  --compression hybrid \
  --format yaml
```

## Development Install

```bash
python3 -m pip install -e .
python3 -B -m unittest discover
```

This workspace has been verified with the local miniforge Python:

```bash
/Users/hunminko/miniforge3/bin/python3 -B -m unittest discover
```

## Snapshot

```bash
prom-digest snapshot \
  --config ./examples/llm-gateway.yaml \
  --window 1h \
  --step 1m \
  --compression hybrid \
  --format yaml
```

Run a local demo without Prometheus:

```bash
python3 -B -m prom_digest snapshot \
  --demo-fixture llm-gateway \
  --compression hybrid \
  --format yaml
```

Budgeted demo output:

```bash
python3 -B -m prom_digest snapshot \
  --demo-fixture llm-gateway \
  --compression token_budget_hybrid \
  --format yaml
```

2D ASCII chart demo output:

```bash
python3 -B -m prom_digest snapshot \
  --demo-fixture llm-gateway \
  --compression ascii_chart \
  --format yaml
```

Hex shape hybrid demo output:

```bash
python3 -B -m prom_digest prompt \
  --demo-fixture complex-llm-gateway \
  --compression token_budget_hex_hybrid
```

JSON output:

```bash
prom-digest snapshot \
  --config ./examples/llm-gateway.yaml \
  --format json
```

Write to a file:

```bash
prom-digest snapshot \
  --config ./examples/llm-gateway.yaml \
  --output snapshot.yaml
```

## Prompt

```bash
prom-digest prompt \
  --config ./examples/llm-gateway.yaml \
  --window 3h \
  --compression hybrid
```

Prompt from the local demo fixture:

```bash
python3 -B -m prom_digest prompt --demo-fixture llm-gateway
```

## API server

```bash
prom-digest serve --config ./examples/llm-gateway.yaml --port 8080
```

Request:

```bash
curl -X POST http://localhost:8080/v1/snapshot \
  -H 'content-type: application/json' \
  -d '{"service":"llm-gateway","window":"1h","step":"1m","compression":"hybrid","format":"json"}'
```

## Compression comparison

Run a deterministic synthetic incident benchmark across the supported compression strategies:

```bash
prom-digest compare-compression --format markdown
```

Compare with a higher-cardinality fixture:

```bash
python3 -B -m prom_digest compare-compression \
  --fixture complex-llm-gateway \
  --format markdown
```

Machine-readable output:

```bash
prom-digest compare-compression --format json
```

## Config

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
    promql: 'histogram_quantile(0.95, sum(rate(http_request_duration_seconds_bucket[5m])) by (le)) * 1000'
    interpretation_hint: "High p95 latency indicates degraded user experience."
```

See [examples/llm-gateway.yaml](examples/llm-gateway.yaml) for a larger profile.

## Development

```bash
python3 -m unittest discover
```

## Current scope

v0.1 includes:

- Prometheus HTTP API `query_range`
- YAML config based PromQL execution
- summary statistics
- trend classification
- rule-based anomaly windows
- representative sampling
- 2D ASCII metric charts for compact shape scanning
- hex16 metric shape encoding for dense LLM context
- YAML/JSON/prompt output
- correlation summary
- hybrid compression sections: events, incident window, top offenders, lagged correlation graph
- local `llm-gateway` demo fixture for snapshots and prompts without Prometheus
- simple `/v1/snapshot` HTTP endpoint
