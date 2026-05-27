# LLM Agent Integration

## Prompt Mode

```bash
prom-digest prompt --config examples/llm-gateway.yaml --window 1h --compression hybrid
```

The output is designed to be pasted directly into an incident-analysis LLM.

## API Mode

```bash
prom-digest serve --config examples/llm-gateway.yaml --port 8080
```

`POST /v1/snapshot`

```json
{
  "service": "llm-gateway",
  "window": "1h",
  "step": "1m",
  "compression": "hybrid",
  "token_budget": 4000,
  "format": "json"
}
```

## MCP-style Tool Shape

```json
{
  "tool": "prom_digest.snapshot",
  "args": {
    "service": "llm-gateway",
    "window": "1h",
    "profile": "llm_service",
    "compression": "hybrid"
  }
}
```
