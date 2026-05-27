# prom-digest Handoff

## Current Location

/Users/hunminko/Dev/prom_digest

Use this path as the working directory in the next Codex session.

## Project Goal

Build prom-digest: an OSS tool that converts Prometheus and PromQL time-series metrics into compact, LLM-friendly diagnostic snapshots for incident analysis.

The product direction is an LLM incident context compiler:

- summarize metric behavior
- extract anomaly windows
- generate event-first timelines
- compare before, during, and after impact
- identify top label offenders
- build lagged correlation graphs
- emit YAML, JSON, and prompt output

## Current Implementation

Python MVP under prom_digest/.

Implemented CLI commands:

    python3 -B -m prom_digest snapshot --help
    python3 -B -m prom_digest prompt --help
    python3 -B -m prom_digest serve --help
    python3 -B -m prom_digest compare-compression --format markdown
    python3 -B -m prom_digest compare-compression --fixture complex-llm-gateway --format markdown
    python3 -B -m prom_digest snapshot --demo-fixture llm-gateway --compression hybrid --format yaml
    python3 -B -m prom_digest snapshot --demo-fixture llm-gateway --compression ascii_chart --format yaml
    python3 -B -m prom_digest snapshot --demo-fixture complex-llm-gateway --compression ascii_chart --format yaml
    python3 -B -m prom_digest prompt --demo-fixture complex-llm-gateway --compression token_budget_hex_hybrid

Compression strategies:

- metric_snapshot
- event_first
- piecewise_shape
- before_during_after
- top_k_offender
- correlation_graph_lag
- ascii_chart (2D ASCII plots)
- hex_shape
- hybrid
- token_budget_hybrid
- token_budget_hex_hybrid

Main files:

- prom_digest/strategies.py: product compression strategies
- prom_digest/snapshot.py: snapshot assembly
- prom_digest/cli.py: CLI including local demo fixture workflow
- prom_digest/compressor.py: metric summary, anomaly, trend, sampling
- prom_digest/evaluation.py: synthetic comparison harness
- examples/llm-gateway.yaml: main config example
- docs/compression-comparison.md: comparison output and recommendation

## Verified Command

Use the miniforge Python, because default Homebrew python3 in /Users/hunminko/Dev/prom_digest is Python 3.14 and does not currently have PyYAML.

    /Users/hunminko/miniforge3/bin/python3 -B -m unittest discover

Last verified result:

    Ran 23 tests
    OK

## Recommended Next Work

1. Add a mock Prometheus HTTP fixture so query_range collection can be tested end-to-end without a real Prometheus server.
2. Add snapshot --input raw-prometheus.json for file-based demos and saved incident replays.
3. Add README/docs examples with a shortened real hybrid YAML excerpt.
4. Add stricter budget tests for very small token budgets.
5. Consider moving the synthetic fixture out of evaluation.py if more demo fixtures are added.

## Start Prompt For Next Session

Continue work in /Users/hunminko/Dev/prom_digest. Read CODEX_GOAL.md, run /Users/hunminko/miniforge3/bin/python3 -B -m unittest discover, then continue improving the prom-digest hybrid compression output and demo workflow.
