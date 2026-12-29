"""SoAI - Scheduler plugin action failure modeling [backend/orchestrator/scheduling/plugin_action_failure.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.errors.error_types import ErrorType
from core.errors.exceptions import ApiError, SoAITimeoutError
from core.errors.public_projection import project_public_error
from core.errors.status_mapping import error_type_to_status_code
from core.media.built_in_speech_catalog import is_built_in_speech_unavailable
from core.media.process_runtime import build_managed_media_dependency_unavailable_error
from core.state.state_names import (
    ORCH_STATE_DISABLED,
    ORCH_STATE_ERROR,
    ORCH_STATE_QUARANTINED,
)
from core.state.state_transition_sets import PLUGIN_MANAGER_TRANSIENT_STATES

if TYPE_CHECKING:
    from core.errors.payload import ErrorPublicPayload
    from core.tasks.task import Task

__all__ = (
    "PluginActionFailure",
    "build_prohibitive_state_failure",
    "build_scheduler_wait_timeout_failure",
)


@dataclass(frozen=True, slots=True)
class PluginActionFailure:
    message: str
    operator_reason: str
    error_type: ErrorType
    public_error: ErrorPublicPayload | None = None
    rejected_task: Task | None = None


def build_scheduler_wait_timeout_failure(task: Task) -> PluginActionFailure:
    message = (
        "The request timed out while waiting for the model backend to become ready. "
        "Retry after it recovers."
    )
    timeout_error = SoAITimeoutError(message)
    timeout_error.public_message = message
    return PluginActionFailure(
        message=message,
        operator_reason=f"Task [{task.task_id}] exceeded the scheduler-wait deadline.",
        error_type=ErrorType.TIMEOUT_ERROR,
        public_error=project_public_error(timeout_error),
        rejected_task=task,
    )


def build_prohibitive_state_failure(plugin_name: str, plugin_status: str) -> PluginActionFailure:
    if is_built_in_speech_unavailable(plugin_name, plugin_status):
        dependency_error = build_managed_media_dependency_unavailable_error("ffmpeg")
        return PluginActionFailure(
            message=dependency_error.message,
            operator_reason=dependency_error.message,
            error_type=ErrorType.PLUGIN_UNAVAILABLE,
            public_error=project_public_error(dependency_error),
        )
    error_type = _resolve_prohibitive_state_error_type(plugin_status)
    message = _resolve_prohibitive_state_user_message(plugin_status)
    operator_reason = f"Plugin '{plugin_name}' is in a prohibitive state: {plugin_status}"
    error = ApiError(
        message, code=error_type.value, http_status=error_type_to_status_code(error_type)
    )
    error.public_message = message
    return PluginActionFailure(
        message=message,
        operator_reason=operator_reason,
        error_type=error_type,
        public_error=project_public_error(error),
    )


def _resolve_prohibitive_state_error_type(plugin_status: str) -> ErrorType:
    if plugin_status == ORCH_STATE_ERROR:
        return ErrorType.PLUGIN_UNAVAILABLE
    if plugin_status == ORCH_STATE_QUARANTINED:
        return ErrorType.PLUGIN_QUARANTINED
    if plugin_status == ORCH_STATE_DISABLED:
        return ErrorType.PLUGIN_DISABLED
    if plugin_status in PLUGIN_MANAGER_TRANSIENT_STATES:
        return ErrorType.PLUGIN_INITIALIZING
    return ErrorType.SERVER_ERROR


def _resolve_prohibitive_state_user_message(plugin_status: str) -> str:
    if plugin_status == ORCH_STATE_ERROR:
        return "The model backend hit a transient error and is recovering. Please retry in a few seconds."
    if plugin_status == ORCH_STATE_QUARANTINED:
        return "This model's backend is quarantined after repeated failures. Review its diagnostics and clear quarantine before retrying."
    if plugin_status == ORCH_STATE_DISABLED:
        return "This model's backend is disabled."
    if plugin_status in PLUGIN_MANAGER_TRANSIENT_STATES:
        return "The model backend is initializing. Please retry in a moment."
    return "The model backend is currently unavailable."
