"""SoAI - Metrics aggregation helpers [backend/metrics/manager/aggregation.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import math
import statistics
from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.errors.exception_logging import log_exception
from core.errors.exceptions import ProcessError
from core.logging.trace import get_logger
from core.metrics.keyspace_base import DIRECTOR_GAUGE_REQUEST_LATENCY_MS
from metrics.manager.type_guards import is_float_deque

if TYPE_CHECKING:
    from metrics.manager.types import MetricValue

__all__ = (
    "StatisticsSnapshot",
    "compute_statistics",
    "extract_tracked_metrics",
    "get_metric_by_dotted_path",
)

LOGGER_NAME = "SoAI.metrics.manager.aggregation"
OPERATION = "metrics_manager.compute_statistics"


@dataclass(frozen=True, slots=True)
class StatisticsSnapshot:
    count: int
    avg: float
    min: float
    max: float
    p95: float

    def to_payload(self) -> dict[str, MetricValue]:
        return {
            "count": self.count,
            "avg": self.avg,
            "min": self.min,
            "max": self.max,
            "p95": self.p95,
        }

    def select(self, field: str) -> int | float | None:
        match field:
            case "count":
                return self.count
            case "avg":
                return self.avg
            case "min":
                return self.min
            case "max":
                return self.max
            case "p95":
                return self.p95
            case _:
                return None


def compute_statistics(data: list[float]) -> StatisticsSnapshot:
    logger = get_logger(LOGGER_NAME)
    if not data:
        return StatisticsSnapshot(count=0, avg=0.0, min=0.0, max=0.0, p95=0.0)
    try:
        count = len(data)
        if count == 1:
            value = round(data[0], 4)
            return StatisticsSnapshot(count=1, avg=value, min=value, max=value, p95=value)
        sorted_data = sorted(data)
        p95_index = min(count - 1, max(0, math.ceil(count * 0.95) - 1))
        return StatisticsSnapshot(
            count=count,
            avg=round(statistics.mean(data), 4),
            min=round(sorted_data[0], 4),
            max=round(sorted_data[-1], 4),
            p95=round(sorted_data[p95_index], 4),
        )
    except TypeError as exception:
        log_exception(
            logger,
            exception,
            message="Non-numeric data found in timing deque",
            operation=OPERATION,
            level="warning",
        )
        raise ProcessError(
            "Metrics statistics computation failed due to non-numeric data.",
            details={"reason": str(exception)},
        ) from exception


def get_metric_by_dotted_path(metrics_root: MetricValue, path: str) -> MetricValue | None:
    parts = path.split(".")
    for index, part in enumerate(parts):
        if not part.endswith("_stats"):
            continue
        metric_name = part.removesuffix("_stats")
        if not metric_name:
            return None
        current = _get_metric_value(metrics_root, parts[:index] + [metric_name])
        if not is_float_deque(current):
            return None
        stats = compute_statistics(list(current))
        return stats.select(parts[index + 1]) if index + 1 < len(parts) else stats.to_payload()
    return _get_metric_value(metrics_root, parts)


def _get_metric_value(metrics_root: MetricValue, parts: list[str]) -> MetricValue | None:
    current = metrics_root
    for part in parts:
        if not isinstance(current, dict):
            return None
        next_value = current.get(part)
        if next_value is None:
            return None
        current = next_value
    return current


def extract_tracked_metrics(
    metrics_root: MetricValue,
    tracked_keys: list[str],
) -> dict[str, int | float]:
    result: dict[str, int | float] = {}
    statistics_by_path: dict[str, StatisticsSnapshot | None] = {}
    for key in tracked_keys:
        deque_path, selector_suffix, stat_name = key.rpartition("_stats.")
        value: MetricValue
        if selector_suffix:
            if deque_path not in statistics_by_path:
                deque_value = get_metric_by_dotted_path(metrics_root, deque_path)
                statistics_by_path[deque_path] = (
                    compute_statistics(list(deque_value)) if is_float_deque(deque_value) else None
                )
            snapshot = statistics_by_path[deque_path]
            value = snapshot.select(stat_name) if snapshot is not None else None
        else:
            value = get_metric_by_dotted_path(metrics_root, key)
        if isinstance(value, int | float) and (
            not isinstance(value, float) or math.isfinite(value)
        ):
            if value <= 0 and key == ".".join(DIRECTOR_GAUGE_REQUEST_LATENCY_MS):
                continue
            result[key] = value
    return result
