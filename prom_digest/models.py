from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class Point:
    timestamp: float
    value: float


@dataclass(frozen=True)
class QuerySpec:
    name: str
    promql: str
    unit: str = ""
    group: str = "default"
    importance: str = "medium"
    interpretation_hint: str = ""


@dataclass(frozen=True)
class Series:
    name: str
    query_name: str
    group: str
    unit: str
    labels: dict[str, str]
    points: list[Point]
    importance: str = "medium"
    interpretation_hint: str = ""


@dataclass(frozen=True)
class RuntimeConfig:
    prometheus_base_url: str
    timeout_seconds: float
    scope: dict[str, Any]
    window: str
    step: str
    queries: list[QuerySpec]
    prometheus_headers: dict[str, str] = field(default_factory=dict)
    anomaly_rules: dict[str, Any] = field(default_factory=dict)
    recommended_next_queries: list[dict[str, str]] = field(default_factory=list)
    compression_strategy: str = "metric_snapshot"
    token_budget: int | None = None
