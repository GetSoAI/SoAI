"""SoAI - Tool call terminal wait coordination [backend/orchestrator/tool_calls/wait_for_terminal.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import time
from contextlib import contextmanager
from typing import TYPE_CHECKING

from core.concurrency.deadlines import deadline_remaining_clamped, is_deadline_expired
from core.errors.exceptions import SoAITimeoutError, StateError
from core.errors.public_projection import project_public_error
from core.studio.submission import build_studio_task_id, build_studio_tool_request_id
from core.studio.tool_intent import StudioToolIntent
from core.timing.constants import EXTENDED_TIMEOUT_SEC
from core.timing.epoch import epoch_ms
from core.tool_calls.status_values import (
    TOOL_CALL_STATUS_ERROR,
    is_terminal_tool_call_status,
    resolve_terminal_tool_call_payload,
)
from core.types.json_value import copy_json_value
from core.validation.integers import is_non_negative_strict_int

if TYPE_CHECKING:
    from collections.abc import Generator

    from core.logging.protocols import LoggerProtocol
    from core.orchestrator.types import MCPToolContext
    from core.tool_calls.protocols import DatabaseToolCallsProtocol
    from core.types.json import JSONDict, JSONValue

__all__ = (
    "ToolCallObservations",
    "is_tool_call_timeout_payload",
    "resolve_tool_call_timeout_duration_ms",
    "wait_for_existing_tool_call_terminal",
)

_TOOL_CALL_IN_PROGRESS_WAIT_TIMEOUT_SECONDS: float = 120.0
_TOOL_CALL_TIMEOUT_CODE: str = "tool_call_timeout"
_TOOL_CALL_MISSING_CODE: str = "tool_call_missing"


class _ToolCallObservation:
    def __init__(self) -> None:
        self.waiters = 0
        self.next_read_at = 0.0
        self.last_read_started_at: float | None = None
        self._interval = 0.05
        self._row: JSONDict | None = None
        self._read_lock = asyncio.Lock()

    async def read(
        self,
        database: DatabaseToolCallsProtocol,
        storage_call_id: str,
        *,
        at_or_after: float | None,
        refresh_deadline: float | None = None,
    ) -> JSONDict | None:
        async with self._read_lock:
            now = time.monotonic()
            last_started_at = self.last_read_started_at
            required_read_time = (
                at_or_after
                if refresh_deadline is None or self.next_read_at >= refresh_deadline
                else None
            )
            if (
                last_started_at is None
                or now >= self.next_read_at
                or (required_read_time is not None and last_started_at < required_read_time)
            ):
                self._row = await database.get_tool_call_by_storage_id(storage_call_id)
                self.last_read_started_at = now
                self.next_read_at = time.monotonic() + self._interval
                self._interval = min(1.0, self._interval * 1.5)
            return self._row


class ToolCallObservations:
    def __init__(self) -> None:
        self._by_storage_id: dict[str, _ToolCallObservation] = {}

    @contextmanager
    def join(self, storage_call_id: str) -> Generator[_ToolCallObservation]:
        observation = self._by_storage_id.get(storage_call_id)
        if observation is None:
            observation = _ToolCallObservation()
            self._by_storage_id[storage_call_id] = observation
        observation.waiters += 1
        try:
            yield observation
        finally:
            observation.waiters -= 1
            if not observation.waiters:
                del self._by_storage_id[storage_call_id]


def _build_tool_call_timeout_payload() -> JSONDict:
    return {
        "error": "Tool call did not complete before its execution deadline.",
        "code": _TOOL_CALL_TIMEOUT_CODE,
    }


def _build_tool_call_missing_payload() -> JSONDict:
    return {
        "error": "Tool call is already in progress but the persisted record is missing.",
        "code": _TOOL_CALL_MISSING_CODE,
    }


def resolve_tool_call_timeout_duration_ms(existing_call: JSONDict | None) -> int:
    if existing_call is None:
        return 0
    started_at_ms = existing_call.get("started_at_ms")
    if not is_non_negative_strict_int(started_at_ms):
        return 0
    return max(0, int(epoch_ms()) - started_at_ms)


def is_tool_call_timeout_payload(value: JSONValue) -> bool:
    if not isinstance(value, dict):
        return False
    code_value = value.get("code")
    return code_value == _TOOL_CALL_TIMEOUT_CODE


async def wait_for_existing_tool_call_terminal(
    *,
    database_tool_calls: DatabaseToolCallsProtocol,
    observations: ToolCallObservations,
    tool_context: MCPToolContext,
    storage_call_id: str,
    logger: LoggerProtocol,
    deadline_monotonic: float | None = None,
    image_intent: StudioToolIntent | None = None,
    trace_id: str | None = None,
    observe_only: bool = False,
    wait_timeout_seconds: float | None = None,
) -> JSONValue:
    start_time = time.monotonic()
    observation_deadline = start_time + (
        _TOOL_CALL_IN_PROGRESS_WAIT_TIMEOUT_SECONDS
        if wait_timeout_seconds is None
        else wait_timeout_seconds
    )
    if deadline_monotonic is not None:
        observation_deadline = min(observation_deadline, deadline_monotonic)
    image_deadline = deadline_monotonic if image_intent is not None else None
    wake_deadline = image_deadline if image_intent is not None else observation_deadline
    with observations.join(storage_call_id) as shared:
        while True:
            now_monotonic = time.monotonic()
            deadline_expired = deadline_monotonic is not None and is_deadline_expired(
                deadline_monotonic,
            )
            if image_intent is not None and deadline_expired:
                failure = SoAITimeoutError(
                    "Image observation reached its deadline; the accepted job remains owned by its executor."
                )
                failure.public_message = failure.message
                failure.public_details = {"reason": "image_observation_timeout"}
                public = project_public_error(failure, trace_id=trace_id)
                return {
                    "error": public.message,
                    "code": public.code,
                    "trace_id": public.trace_id,
                    "details": public.details,
                    "studio_task": {
                        "task_id": build_studio_task_id(
                            tool_context.user_id,
                            build_studio_tool_request_id(storage_call_id=storage_call_id),
                            "studio_tool",
                        ),
                        "output_index": 0,
                    },
                }
            observation_expired = image_intent is None and (
                now_monotonic >= observation_deadline or deadline_expired
            )
            if observation_expired and not observe_only:
                logger.warning(
                    "Tool call wait timed out (conv_id=%s, message_index=%s, storage_call_id=%s).",
                    tool_context.conv_id,
                    tool_context.message_index,
                    storage_call_id,
                )
                timeout_payload = _build_tool_call_timeout_payload()
                finalized = await database_tool_calls.finalize_tool_call_if_unfinished(
                    storage_call_id,
                    status=TOOL_CALL_STATUS_ERROR,
                    error_message=str(timeout_payload["error"]),
                    completed_at_ms=epoch_ms(),
                )
                if finalized is not None:
                    error_value = finalized.get("error")
                    if error_value == timeout_payload["error"]:
                        return timeout_payload
                    return resolve_terminal_tool_call_payload(finalized)
                return _build_tool_call_missing_payload()
            read_at_or_after = None
            if image_deadline is not None:
                read_at_or_after = start_time
            elif observe_only and observation_expired:
                read_at_or_after = observation_deadline
            try:
                async with asyncio.timeout(EXTENDED_TIMEOUT_SEC):
                    persisted = await shared.read(
                        database_tool_calls,
                        storage_call_id,
                        at_or_after=read_at_or_after,
                        refresh_deadline=image_deadline,
                    )
            except TimeoutError as exception:
                raise SoAITimeoutError("Reading the persisted tool call timed out.") from exception
            if persisted is None:
                if observe_only:
                    raise StateError("The claimed tool call record is unavailable.")
                return _build_tool_call_missing_payload()
            status_value = persisted.get("status")
            status = status_value.strip() if isinstance(status_value, str) else ""
            if is_terminal_tool_call_status(status):
                return copy_json_value(resolve_terminal_tool_call_payload(persisted))
            if observe_only and observation_expired:
                raise SoAITimeoutError(
                    "The tool call owner did not settle before the observation deadline."
                )
            wake_at = shared.next_read_at
            if wake_deadline is not None:
                wake_at = min(wake_at, wake_deadline)
            await asyncio.sleep(deadline_remaining_clamped(wake_at))
