from __future__ import annotations

import math
from itertools import combinations
from typing import Any

from .models import Series


def correlations(series_list: list[Series], max_pairs: int = 20) -> list[dict[str, Any]]:
    output: list[dict[str, Any]] = []
    for left, right in combinations(series_list, 2):
        aligned = _align(left, right)
        if len(aligned) < 3:
            continue
        score = _pearson([item[0] for item in aligned], [item[1] for item in aligned])
        if score is None:
            continue
        relation = _relation(score)
        output.append(
            {
                "metrics": [left.name, right.name],
                "relation": relation,
                "score": round(score, 3),
                "note": _note(left.name, right.name, relation),
            }
        )
    output.sort(key=lambda item: abs(float(item["score"])), reverse=True)
    return output[:max_pairs]


def _align(left: Series, right: Series) -> list[tuple[float, float]]:
    left_points = {round(point.timestamp, 3): point.value for point in left.points}
    right_points = {round(point.timestamp, 3): point.value for point in right.points}
    timestamps = sorted(set(left_points) & set(right_points))
    return [(left_points[timestamp], right_points[timestamp]) for timestamp in timestamps]


def _pearson(left_values: list[float], right_values: list[float]) -> float | None:
    left_mean = sum(left_values) / len(left_values)
    right_mean = sum(right_values) / len(right_values)
    left_deltas = [value - left_mean for value in left_values]
    right_deltas = [value - right_mean for value in right_values]
    numerator = sum(left * right for left, right in zip(left_deltas, right_deltas))
    left_denominator = math.sqrt(sum(value * value for value in left_deltas))
    right_denominator = math.sqrt(sum(value * value for value in right_deltas))
    denominator = left_denominator * right_denominator
    if denominator == 0:
        return None
    return numerator / denominator


def _relation(score: float) -> str:
    if score >= 0.7:
        return "strong_positive"
    if score >= 0.4:
        return "moderate_positive"
    if score <= -0.7:
        return "strong_negative"
    if score <= -0.4:
        return "moderate_negative"
    return "weak"


def _note(left_name: str, right_name: str, relation: str) -> str:
    if relation.endswith("positive"):
        return f"{left_name} and {right_name} moved together during the window"
    if relation.endswith("negative"):
        return f"{left_name} and {right_name} moved in opposite directions during the window"
    return f"{left_name} and {right_name} did not move together strongly"

