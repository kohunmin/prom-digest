from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from typing import Any

import yaml

from .duration import parse_duration_seconds
from .models import QuerySpec, RuntimeConfig
from .strategies import normalize_strategy


def load_config(path: str | Path, overrides: dict[str, Any] | None = None) -> RuntimeConfig:
    with Path(path).open("r", encoding="utf-8") as handle:
        raw = yaml.safe_load(handle) or {}
    merged = deepcopy(raw)
    _apply_overrides(merged, overrides or {})
    return parse_config(merged)


def parse_config(raw: dict[str, Any]) -> RuntimeConfig:
    prometheus = raw.get("prometheus") or {}
    scope = raw.get("scope") or {}
    window = raw.get("window") or {}
    profile_name = raw.get("profile")

    base_url = str(prometheus.get("base_url") or raw.get("prom_url") or "http://localhost:9090")
    timeout_seconds = parse_duration_seconds(prometheus.get("timeout", "10s"))
    range_value = str(window.get("range") or raw.get("window") or "1h")
    step_value = str(window.get("step") or raw.get("step") or "1m")

    queries = _load_queries(raw, profile_name, scope)
    if not queries:
        raise ValueError("config must define at least one query")
    compression_strategy, token_budget = _parse_compression(raw.get("compression"))

    return RuntimeConfig(
        prometheus_base_url=base_url.rstrip("/"),
        timeout_seconds=timeout_seconds,
        scope=scope,
        window=range_value,
        step=step_value,
        queries=queries,
        anomaly_rules=raw.get("anomaly_rules") or {},
        recommended_next_queries=raw.get("recommended_next_queries") or [],
        compression_strategy=compression_strategy,
        token_budget=token_budget,
    )


def _apply_overrides(raw: dict[str, Any], overrides: dict[str, Any]) -> None:
    if "prom_url" in overrides and overrides["prom_url"]:
        raw.setdefault("prometheus", {})["base_url"] = overrides["prom_url"]
    if "window" in overrides and overrides["window"]:
        raw.setdefault("window", {})["range"] = overrides["window"]
    if "step" in overrides and overrides["step"]:
        raw.setdefault("window", {})["step"] = overrides["step"]
    if "service" in overrides and overrides["service"]:
        raw.setdefault("scope", {})["service"] = overrides["service"]
    if "env" in overrides and overrides["env"]:
        raw.setdefault("scope", {})["env"] = overrides["env"]
    if "profile" in overrides and overrides["profile"]:
        raw["profile"] = overrides["profile"]
    if "compression" in overrides and overrides["compression"]:
        raw["compression"] = overrides["compression"]
    if "token_budget" in overrides and overrides["token_budget"]:
        compression = raw.setdefault("compression", {})
        if isinstance(compression, dict):
            compression["token_budget"] = overrides["token_budget"]
        else:
            raw["compression"] = {"strategy": compression, "token_budget": overrides["token_budget"]}


def _parse_compression(raw: Any) -> tuple[str, int | None]:
    if raw is None:
        return "metric_snapshot", None
    if isinstance(raw, str):
        return normalize_strategy(raw), None
    if isinstance(raw, dict):
        strategy = normalize_strategy(str(raw.get("strategy") or raw.get("mode") or "metric_snapshot"))
        token_budget = raw.get("token_budget")
        return strategy, int(token_budget) if token_budget else None
    raise ValueError("compression must be a string or mapping")


def _load_queries(raw: dict[str, Any], profile_name: str | None, scope: dict[str, Any]) -> list[QuerySpec]:
    if profile_name:
        profiles = raw.get("profiles") or {}
        if profile_name not in profiles:
            raise ValueError(f"profile {profile_name!r} not found in config")
        return _flatten_query_tree(profiles[profile_name].get("queries") or {}, scope)

    if "queries" in raw:
        return _flatten_query_tree(raw.get("queries") or [], scope)

    profiles = raw.get("profiles") or {}
    if len(profiles) == 1:
        only_profile = next(iter(profiles.values()))
        return _flatten_query_tree(only_profile.get("queries") or {}, scope)

    return []


def _flatten_query_tree(node: Any, scope: dict[str, Any], default_group: str = "default") -> list[QuerySpec]:
    queries: list[QuerySpec] = []
    if isinstance(node, list):
        for item in node:
            if not isinstance(item, dict):
                continue
            query = _query_from_dict(item, default_group, scope)
            queries.append(query)
    elif isinstance(node, dict):
        for group, child in node.items():
            if isinstance(child, list):
                queries.extend(_flatten_query_tree(child, scope, str(group)))
            elif isinstance(child, dict) and "promql" in child:
                queries.append(_query_from_dict(child, str(group), scope))
            elif isinstance(child, dict):
                queries.extend(_flatten_query_tree(child, scope, str(group)))
    return queries


def _query_from_dict(item: dict[str, Any], default_group: str, scope: dict[str, Any]) -> QuerySpec:
    name = str(item["name"])
    promql = _substitute_scope(str(item["promql"]), scope)
    return QuerySpec(
        name=name,
        promql=promql,
        unit=str(item.get("unit") or ""),
        group=str(item.get("group") or default_group),
        importance=str(item.get("importance") or "medium"),
        interpretation_hint=str(item.get("interpretation_hint") or ""),
    )


def _substitute_scope(promql: str, scope: dict[str, Any]) -> str:
    result = promql
    for key, value in scope.items():
        result = result.replace(f"${key}", str(value))
    return result
