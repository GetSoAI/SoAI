"""SoAI - Subagent background child tool-call updates [backend/core/tool_calls/subagent_background_child_updates.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.agent.subagent_child_tool_calls import SubagentBackgroundChildUpdate
from core.assistant_timeline.tool_result_truncation import (
    TIMELINE_TOOL_RESULT_OUTPUT_INLINE_MAX_CHARS,
)
from core.database.requests import UpdateSubagentChildToolCallRequest
from core.errors.exception_coercion import coerce_to_soai_error
from core.errors.exception_logging import log_handled_exception
from core.errors.exceptions import StateError
from core.errors.unexpected_exceptions import HANDLED_RUNTIME_EXCEPTIONS
from core.serialization.json import serialize_json_compact_stable_strict
from core.tool_calls.live_update_identity import ToolCallLiveUpdateIdentity
from core.tool_calls.live_update_publishing import publish_tool_call_live_update
from core.tool_calls.status_values import TOOL_CALL_STATUS_RUNNING
from core.validation.integers import is_strict_int

if TYPE_CHECKING:
    from core.agent.protocols import SubagentBackgroundChildRegistryProtocol
    from core.agent.subagent_child_tool_calls import SubagentChildToolCallTarget
    from core.events.protocols import EventBusProtocol
    from core.logging.protocols import LoggerProtocol
    from core.tool_calls.protocols import DatabaseToolCallsProtocol
    from core.types.json import JSONDict, JSONValue

__all__ = (
    "SubagentBackgroundChildResultWriter",
    "accept_subagent_background_child",
)

OPERATION_SUBAGENT_BACKGROUND_CHILD_PUBLISH = "core.tool_calls.subagent_background_child.publish"


async def accept_subagent_background_child(
    *,
    registry: SubagentBackgroundChildRegistryProtocol,
    target: SubagentChildToolCallTarget,
    owner_task_id: str,
    accepted_result: JSONValue,
) -> None:
    sink = registry.resolve(target.parent)
    if sink is None or not await sink.accept_background_child(
        child_call_id=target.child_call_id,
        owner_task_id=owner_task_id,
        accepted_result=accepted_result,
    ):
        raise StateError("Background work in a subagent requires the subagent to be running.")


def _require_row_int(row: JSONDict, field_name: str) -> int:
    value = row.get(field_name)
    if not is_strict_int(value):
        raise StateError(f"Subagent parent tool call row field {field_name!r} is missing.")
    return value


def _require_row_str(row: JSONDict, field_name: str) -> str:
    value = row.get(field_name)
    if not isinstance(value, str) or not value:
        raise StateError(f"Subagent parent tool call row field {field_name!r} is missing.")
    return value


async def _update_in_running_subagent(
    registry: SubagentBackgroundChildRegistryProtocol,
    target: SubagentChildToolCallTarget,
    update: SubagentBackgroundChildUpdate,
) -> bool:
    sink = registry.resolve(target.parent)
    if sink is None:
        return False
    return await sink.update_background_child(
        child_call_id=target.child_call_id,
        update=update,
    )


def _read_row_optional_str(row: JSONDict, field_name: str) -> str | None:
    value = row.get(field_name)
    return value if isinstance(value, str) else None


def _read_row_optional_int(row: JSONDict, field_name: str) -> int | None:
    value = row.get(field_name)
    return value if is_strict_int(value) else None


@dataclass(frozen=True, slots=True)
class SubagentBackgroundChildResultWriter:

    registry: SubagentBackgroundChildRegistryProtocol
    database_tool_calls: DatabaseToolCallsProtocol
    event_bus: EventBusProtocol
    logger: LoggerProtocol
    trace_id: str
    target: SubagentChildToolCallTarget
    owner_task_id: str

    async def update(
        self,
        *,
        status: str,
        duration_ms: int,
        error_message: str | None,
        result_payload: JSONValue | None,
        activity_output: JSONDict | None = None,
    ) -> None:
        if activity_output is not None:
            activity = dict(activity_output)
            text = activity.get("output")
            end = activity.get("next_output_offset_chars")
            if isinstance(text, str) and is_strict_int(end):
                retained = text[-TIMELINE_TOOL_RESULT_OUTPUT_INLINE_MAX_CHARS:]
                activity["output"] = retained
                activity["output_offset_chars"] = end - len(retained)
            result_payload = {
                **(result_payload if isinstance(result_payload, dict) else {}),
                **activity,
            }
        update = SubagentBackgroundChildUpdate(
            owner_task_id=self.owner_task_id,
            status=status,
            duration_ms=duration_ms,
            error_message=error_message,
            result_payload=result_payload,
        )
        if await _update_in_running_subagent(self.registry, self.target, update):
            return
        row = await self.database_tool_calls.update_subagent_child_tool_call(
            self._build_stored_child_update(update),
        )
        if row is not None:
            await self._publish_parent_row_update(row, required=status == TOOL_CALL_STATUS_RUNNING)

    def _build_stored_child_update(
        self,
        update: SubagentBackgroundChildUpdate,
    ) -> UpdateSubagentChildToolCallRequest:
        parent = self.target.parent
        return UpdateSubagentChildToolCallRequest(
            conv_id=parent.conv_id,
            assistant_turn_at_ms=parent.assistant_turn_at_ms,
            model_variant_index=parent.model_variant_index,
            parent_call_id=parent.parent_call_id,
            child_call_id=self.target.child_call_id,
            owner_task_id=update.owner_task_id,
            status=update.status,
            duration_ms=update.duration_ms,
            error_message=update.error_message,
            tool_result=(
                serialize_json_compact_stable_strict(update.result_payload)
                if update.result_payload is not None
                else None
            ),
        )

    async def _publish_parent_row_update(self, row: JSONDict, *, required: bool) -> None:
        parent = self.target.parent
        try:
            await publish_tool_call_live_update(
                event_bus=self.event_bus,
                database_tool_calls=self.database_tool_calls,
                identity=ToolCallLiveUpdateIdentity(
                    user_id=self.target.user_id,
                    conv_id=parent.conv_id,
                    request_id=None,
                    assistant_at_ms=_require_row_int(row, "assistant_at_ms"),
                    assistant_turn_at_ms=parent.assistant_turn_at_ms,
                    model_variant_index=parent.model_variant_index,
                ),
                call_id=parent.parent_call_id,
                event_type="tool_call_updated",
                tool_payload=row,
                status=_require_row_str(row, "status"),
                duration_ms=None,
                started_at_ms=None,
                tool_result=None,
                error_message=_read_row_optional_str(row, "error"),
                completed_at_ms=_read_row_optional_int(row, "completed_at_ms"),
            )
        except HANDLED_RUNTIME_EXCEPTIONS as exception:
            if required:
                raise
            coerced = coerce_to_soai_error(
                exception,
                operation=OPERATION_SUBAGENT_BACKGROUND_CHILD_PUBLISH,
                trace_id=self.trace_id,
            )
            log_handled_exception(
                self.logger,
                coerced,
                message="Failed to publish subagent background child update (non-critical).",
                trace_id=self.trace_id,
                operation=OPERATION_SUBAGENT_BACKGROUND_CHILD_PUBLISH,
                level="warning",
                details={"call_id": parent.parent_call_id},
            )
