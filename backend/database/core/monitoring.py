"""SoAI - Database I/O throughput monitoring [backend/database/core/monitoring.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass

import psutil

from core.database.protocols import DatabaseMetricsRecorderProtocol
from core.errors.exception_logging import log_exception, log_handled_exception
from core.errors.recoverable_exceptions import RECOVERABLE_EXCEPTIONS
from core.logging.trace import get_logger
from core.metrics.keyspace_base import (
    METRIC_BLOCK_DATABASE,
    METRIC_METRIC_GAUGES,
    METRIC_METRIC_TIMINGS,
)
from core.system.process_io import read_current_process_io
from core.timing.epoch import epoch_ms
from core.timing.monotonic import monotonic_ms
from database.internal_protocols import ProcessIOCountersProtocol

__all__ = (
    "ProcessIOMonitorState",
    "emit_gauge",
    "monitor_process_io",
    "record_write_duration",
    "schedule_metrics_action",
)

LOGGER_NAME = "SoAI.database.core.monitoring"
OPERATION_DATABASE_MONITORING_METRICS_ACTION = "database.monitoring.metrics_action"
OPERATION_DATABASE_MONITORING_PROCESS_IO_COUNTERS = "database.monitoring.process_io_counters"
PROCESS_IO_QUERY_EXCEPTIONS = (OSError, psutil.Error) + RECOVERABLE_EXCEPTIONS


def schedule_metrics_action[R](
    metrics_recorder: DatabaseMetricsRecorderProtocol | None,
    bound_loop: asyncio.AbstractEventLoop | None,
    action: Callable[..., R],
    *args: str | float,
    **named_values: float,
) -> None:
    logger = get_logger(LOGGER_NAME)
    if metrics_recorder is None:
        return
    if bound_loop is None or bound_loop.is_closed():
        return

    def _invoke() -> None:
        logger = get_logger(LOGGER_NAME)
        try:
            action(*args, **named_values)
        except RECOVERABLE_EXCEPTIONS as exception:
            log_exception(
                logger,
                exception,
                message="Metrics action failed.",
                operation=OPERATION_DATABASE_MONITORING_METRICS_ACTION,
                level="warning",
            )

    try:
        bound_loop.call_soon_threadsafe(_invoke)
    except RuntimeError:
        logger.debug("Event loop unavailable for metrics action, skipping.")


def emit_gauge(
    metrics_recorder: DatabaseMetricsRecorderProtocol | None,
    bound_loop: asyncio.AbstractEventLoop | None,
    *keys: str,
    value: float,
) -> None:
    if not metrics_recorder:
        return
    schedule_metrics_action(
        metrics_recorder,
        bound_loop,
        metrics_recorder.set_gauge,
        *keys,
        value=value,
    )


def record_write_duration(
    metrics_recorder: DatabaseMetricsRecorderProtocol | None,
    bound_loop: asyncio.AbstractEventLoop | None,
    op_start_time_ms: int,
) -> None:
    if not metrics_recorder:
        return
    duration_ms = max(0, monotonic_ms() - int(op_start_time_ms))
    schedule_metrics_action(
        metrics_recorder,
        bound_loop,
        metrics_recorder.record_timing,
        METRIC_BLOCK_DATABASE,
        METRIC_METRIC_TIMINGS,
        "write_op_duration_ms",
        duration_ms=float(duration_ms),
    )


@dataclass(frozen=True, slots=True)
class ProcessIOMonitorState:
    counters: ProcessIOCountersProtocol | None = None
    checked_at: float = 0.0
    read_rate_kbps: float = 0.0
    write_rate_kbps: float = 0.0
    available: bool = False
    last_sample_ms: int = 0
    sampling_failed: bool = False


def monitor_process_io(
    now: float,
    previous: ProcessIOMonitorState,
    metrics_recorder: DatabaseMetricsRecorderProtocol | None,
    bound_loop: asyncio.AbstractEventLoop | None,
) -> ProcessIOMonitorState:
    logger = get_logger(LOGGER_NAME)
    try:
        counters = read_current_process_io()
    except PROCESS_IO_QUERY_EXCEPTIONS as exception:
        if not previous.sampling_failed:
            log_handled_exception(
                logger,
                exception,
                message="Process I/O monitoring is unavailable; database writes remain operational.",
                operation=OPERATION_DATABASE_MONITORING_PROCESS_IO_COUNTERS,
                level="warning",
            )
        state = ProcessIOMonitorState(
            read_rate_kbps=previous.read_rate_kbps,
            write_rate_kbps=previous.write_rate_kbps,
            last_sample_ms=previous.last_sample_ms,
            sampling_failed=True,
        )
    else:
        if previous.sampling_failed:
            logger.info("Process I/O monitoring recovered; collecting a new rate baseline.")
        elapsed = now - previous.checked_at
        available = (
            previous.counters is not None
            and elapsed > 0.0
            and counters.read_bytes >= previous.counters.read_bytes
            and counters.write_bytes >= previous.counters.write_bytes
        )
        read_rate = previous.read_rate_kbps
        write_rate = previous.write_rate_kbps
        last_sample_ms = previous.last_sample_ms
        if available and previous.counters is not None:
            read_rate = (counters.read_bytes - previous.counters.read_bytes) / elapsed / 1024
            write_rate = (counters.write_bytes - previous.counters.write_bytes) / elapsed / 1024
            last_sample_ms = epoch_ms()
            emit_gauge(
                metrics_recorder,
                bound_loop,
                METRIC_BLOCK_DATABASE,
                METRIC_METRIC_GAUGES,
                "process_read_kbps",
                value=read_rate,
            )
            emit_gauge(
                metrics_recorder,
                bound_loop,
                METRIC_BLOCK_DATABASE,
                METRIC_METRIC_GAUGES,
                "process_write_kbps",
                value=write_rate,
            )
        state = ProcessIOMonitorState(
            counters=counters,
            checked_at=now,
            read_rate_kbps=read_rate,
            write_rate_kbps=write_rate,
            available=available,
            last_sample_ms=last_sample_ms,
        )
    emit_gauge(
        metrics_recorder,
        bound_loop,
        METRIC_BLOCK_DATABASE,
        METRIC_METRIC_GAUGES,
        "process_io_available",
        value=float(state.available),
    )
    emit_gauge(
        metrics_recorder,
        bound_loop,
        METRIC_BLOCK_DATABASE,
        METRIC_METRIC_GAUGES,
        "process_io_last_sample_ms",
        value=float(state.last_sample_ms),
    )
    return state
