from __future__ import annotations

import re
from datetime import timedelta


_DURATION_RE = re.compile(r"(?P<value>\d+(?:\.\d+)?)(?P<unit>ms|s|m|h|d|w)")
_UNIT_SECONDS = {
    "ms": 0.001,
    "s": 1,
    "m": 60,
    "h": 3600,
    "d": 86400,
    "w": 604800,
}


def parse_duration_seconds(value: str | int | float) -> float:
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip()
    if not text:
        raise ValueError("duration cannot be empty")

    total = 0.0
    position = 0
    for match in _DURATION_RE.finditer(text):
        if match.start() != position:
            raise ValueError(f"invalid duration: {value!r}")
        position = match.end()
        total += float(match.group("value")) * _UNIT_SECONDS[match.group("unit")]

    if position != len(text) or total <= 0:
        raise ValueError(f"invalid duration: {value!r}")
    return total


def parse_duration_timedelta(value: str | int | float) -> timedelta:
    return timedelta(seconds=parse_duration_seconds(value))

