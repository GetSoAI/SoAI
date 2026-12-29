"""SoAI - Bounded Studio inference lifecycle diagnostics [backend/core/studio/lifecycle_logging.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from logging import INFO
from typing import TYPE_CHECKING, Literal

from core.logging.inference_configuration import log_inference_configuration
from core.logging.redaction import is_sensitive_key, redact_value
from core.logging.trace import get_context_trace_id
from core.media.image_contracts import IMAGE_REQUEST_PARAMETER_ROLES
from core.studio.image_execution import ImageExecutionPolicy
from core.types.json import JSONDict, is_json_dict
from core.validation.strict_integer import is_strict_int

if TYPE_CHECKING:
    from core.logging.trace import TraceLogger
    from core.tasks.task import Task

__all__ = ("log_studio_lifecycle",)

_SAFE_ROLES = frozenset(
    {
        "width",
        "height",
        "num_inference_steps",
        "guidance_scale",
        "true_cfg_scale",
        "strength",
        "image_seed",
        "image_count",
        "scale_factor",
    }
)


def _studio_origin(task: Task) -> str:
    submission = task.metadata.get("studio_submission")
    namespace = submission.get("namespace") if is_json_dict(submission) else None
    if namespace == "studio_follow_up":
        return "follow_up"
    if namespace != "studio_tool":
        return "studio"
    recipe = task.metadata.get("image_recipe")
    provenance = recipe.get("provenance") if is_json_dict(recipe) else None
    origin = provenance.get("origin") if is_json_dict(provenance) else None
    return "chat" if is_json_dict(origin) and origin.get("type") == "chat" else "tool"


def _effective_settings(payload: JSONDict) -> dict[str, str]:
    settings: dict[str, str] = {}
    for field, role in IMAGE_REQUEST_PARAMETER_ROLES:
        if role not in _SAFE_ROLES:
            continue
        value = payload.get(field)
        if is_strict_int(value) or isinstance(value, float):
            settings[field] = redact_value(field, value)
        elif (
            role == "image_seed"
            and isinstance(value, str)
            and len(value) <= 20
            and value.isascii()
            and value.isdecimal()
        ):
            settings[field] = redact_value(field, value)
    return settings


def log_studio_lifecycle(
    task: Task,
    phase: Literal["accepted", "dispatched", "terminal"],
    logger: TraceLogger,
    *,
    payload: JSONDict | None = None,
) -> bool:
    context = task.orchestration_context
    execution = context.image_execution if context is not None else None
    if execution is None or execution.policy is not ImageExecutionPolicy.STUDIO or context is None:
        return False
    if not logger.isEnabledFor(INFO):
        return True
    trace_id = get_context_trace_id(context.event.context) if context.event is not None else None
    if trace_id is None:
        persisted_trace_id = context.request_context_data.get("trace_id")
        trace_id = persisted_trace_id if isinstance(persisted_trace_id, str) else None
    snapshot = execution.snapshot
    logged_trace_id = redact_value("trace_id", trace_id or task.task_id, max_length=256)
    logged_model = redact_value("model", snapshot.universal_id, max_length=256)
    logged_plugin = redact_value("plugin", context.plugin_name)
    elapsed_ms = (
        task.completed_at_ms - task.created_at_ms
        if task.completed_at_ms is not None and task.completed_at_ms >= task.created_at_ms
        else None
    )
    logger.info(
        "Studio %s. task_id=%r trace_id=%r origin=%s operation=%s model=%r plugin=%r profile=%r attempt=%d output_start_index=%d output_count=%d total_outputs=%d status=%s elapsed_ms=%s",
        phase,
        redact_value("task_id", task.task_id, max_length=256),
        logged_trace_id,
        _studio_origin(task),
        snapshot.binding.operation,
        logged_model,
        logged_plugin,
        redact_value("profile", snapshot.binding.parameter_profile_id),
        execution.authorized_attempts,
        execution.global_output_index(0),
        execution.output_count,
        execution.archived_outputs.total if execution.archived_outputs else execution.output_count,
        task.status.value,
        elapsed_ms,
    )
    if payload is not None:
        log_inference_configuration(
            logger,
            plugin=logged_plugin,
            model=logged_model,
            trace_id=logged_trace_id,
            startup={
                name: redact_value(name, value)
                for name, value in context.startup_params.items()
                if name.isascii()
                and name.isidentifier()
                and not is_sensitive_key(name)
                and isinstance(value, bool | int | float)
            },
            inference=_effective_settings(payload),
            request_details={"Operation": snapshot.binding.operation},
            schema=({}, {}),
        )
    return True
