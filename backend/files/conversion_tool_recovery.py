"""SoAI - Reconcile terminal file conversion results into live tool calls [backend/files/conversion_tool_recovery.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.errors.exception_logging import log_handled_exception
from core.errors.exceptions import DatabaseError, StateError
from core.logging.rate_limited_logger import RateLimitedLogger
from core.logging.trace import get_logger
from core.tasks.periodic import wait_for_periodic_tick
from core.timing.constants import (
    BACKGROUND_TIMEOUT_SEC,
    LOCAL_IO_TIMEOUT_SEC,
    LONG_REQUEST_TIMEOUT_SEC,
)
from core.timing.retry_backoff import compute_exponential_backoff_seconds
from core.tool_calls.active_owned_tool_call import FILE_CONVERSION_TOOL_NAME
from core.tool_calls.deferred_tool_call_events import publish_deferred_tool_call_completed_event
from core.tool_calls.deferred_tool_call_row import normalize_deferred_tool_call_row
from core.validation.strict_numbers import coerce_optional_non_negative_int_strict
from files.conversion_task import accepted_conversion_storage_call, persist_conversion_tool

if TYPE_CHECKING:
    import asyncio

    from core.tasks.protocols import TaskRegistryProtocol
    from core.tool_calls.protocols import DatabaseToolCallsProtocol
    from core.types.json import JSONDict

__all__ = ("reconcile_conversion_tools", "run_conversion_tool_reconciliation")

LOGGER_NAME = "SoAI.files.conversion_tool_recovery"
OPERATION = "files.convert.reconcile_tool"
_PAGE_SIZE = 100
_MAX_BACKOFF_ATTEMPT = 5


async def _reconcile_tool(
    registry: TaskRegistryProtocol, tools: DatabaseToolCallsProtocol, row: JSONDict
) -> None:
    task_id = row.get("owner_task_id")
    if not isinstance(task_id, str) or row.get("tool_name") != FILE_CONVERSION_TOOL_NAME:
        raise StateError("The conversion tool row does not identify its owner.")
    task = await registry.get(task_id, force_refresh=True)
    if task is None:
        latest = await tools.get_tool_call_by_storage_id(str(row["id"]))
        if latest is None or latest.get("status") != row.get("status"):
            return
        raise StateError("The durable conversion task is unavailable.")
    storage_call_id = accepted_conversion_storage_call(task)
    if row.get("id") != storage_call_id:
        raise StateError("The conversion task belongs to a different tool call.")
    if not task.status.is_terminal():
        return
    persisted = await persist_conversion_tool(registry, tools, task, storage_call_id)
    if persisted is None:
        return
    location = normalize_deferred_tool_call_row(persisted)
    if location is None:
        raise StateError("The settled conversion tool row has no conversation location.")
    error_message = persisted.get("error")
    await publish_deferred_tool_call_completed_event(
        event_bus=registry.event_bus,
        row=location,
        call_id=str(persisted["call_id"]),
        tool_name=FILE_CONVERSION_TOOL_NAME,
        user_id=task.user_id,
        status=str(persisted["status"]),
        duration_ms=coerce_optional_non_negative_int_strict(persisted.get("duration_ms")) or 0,
        error_message=error_message if isinstance(error_message, str) else None,
        result_payload=task.result,
    )


def _report_failure(diagnostics: RateLimitedLogger, exception: Exception) -> None:
    emit, suppressed = diagnostics.should_emit()
    if emit:
        log_handled_exception(
            get_logger(LOGGER_NAME),
            exception,
            message="Conversion tool reconciliation is degraded.",
            operation=OPERATION,
            level="warning",
            details={"suppressed": suppressed},
        )


async def reconcile_conversion_tools(
    registry: TaskRegistryProtocol,
    tools: DatabaseToolCallsProtocol,
    diagnostics: RateLimitedLogger | None = None,
) -> bool:
    throttled = diagnostics or RateLimitedLogger(interval_seconds=BACKGROUND_TIMEOUT_SEC)
    after_id = ""
    healthy = True
    while True:
        rows = await registry.database_tasks.query_unsettled_conversion_tools(
            after_storage_call_id=after_id,
            limit=_PAGE_SIZE,
        )
        for row in rows:
            try:
                await _reconcile_tool(registry, tools, row)
            except (DatabaseError, StateError) as exception:
                healthy = False
                _report_failure(throttled, exception)
        if len(rows) < _PAGE_SIZE:
            return healthy
        after_id = str(rows[-1]["id"])


async def run_conversion_tool_reconciliation(
    registry: TaskRegistryProtocol, tools: DatabaseToolCallsProtocol, shutdown: asyncio.Event
) -> None:
    diagnostics = RateLimitedLogger(interval_seconds=BACKGROUND_TIMEOUT_SEC)
    backoff_attempt = 0
    while not shutdown.is_set():
        try:
            healthy = await reconcile_conversion_tools(registry, tools, diagnostics)
        except DatabaseError as exception:
            healthy = False
            _report_failure(diagnostics, exception)
        if healthy and backoff_attempt:
            get_logger(LOGGER_NAME).info("Conversion tool reconciliation recovered.")
        backoff_attempt = 0 if healthy else min(backoff_attempt + 1, _MAX_BACKOFF_ATTEMPT)
        delay = compute_exponential_backoff_seconds(
            backoff_attempt,
            base_seconds=LOCAL_IO_TIMEOUT_SEC,
            maximum_seconds=LONG_REQUEST_TIMEOUT_SEC,
            jitter_ratio=0.1,
        )
        if not await wait_for_periodic_tick(stop_event=shutdown, interval_seconds=delay):
            return
