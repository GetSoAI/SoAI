"""SoAI - Model context creation and task configuration logging [backend/orchestrator/lifecycle/task_tracking/model_context.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING

from core.errors.exceptions import StateError
from core.logging.inference_configuration import log_inference_configuration
from core.logging.redaction import redact_value
from core.logging.trace import TraceLogger
from core.models.model_context import ModelContext, image_artifact_evidence
from core.models.model_info_fields import coerce_plugin_name
from core.models.parameter_context import (
    classify_parameters_and_build_fingerprint,
    resolve_context_effective_parameters,
    resolve_context_startup_parameters,
)
from core.models.protocols import ParameterManagerProtocol
from core.models.provider_backing import get_model_provider_id
from core.models.source_identifier import require_source_model_id
from core.openai.upstream_request_customization import (
    SOAI_OPENAI_CUSTOM_REQUEST_FIELDS_PARAMETER,
    summarize_openai_request_customization_for_log,
)
from core.studio.accepted_parameters import require_accepted_image_parameters
from core.studio.execution_policy import resolve_task_image_execution
from core.tasks.task import Task
from core.types.json import JSONDict

if TYPE_CHECKING:
    from core.types.json import JSONValue

__all__ = (
    "build_model_context",
    "build_startup_model_context",
    "resolve_model_source_id",
    "resolve_model_universal_id",
    "write_task_configuration_log",
)


def resolve_model_universal_id(task: Task, model_info: Mapping[str, JSONValue]) -> str:
    universal_id_raw = model_info.get("universal_id")
    if isinstance(universal_id_raw, str) and universal_id_raw:
        return universal_id_raw
    context = task.require_orchestration_context()
    for execution_universal_id in context.execution_universal_ids:
        if isinstance(execution_universal_id, str) and execution_universal_id:
            return execution_universal_id
    raise StateError("Model info missing universal_id.")


def resolve_model_source_id(model_info: Mapping[str, JSONValue]) -> str:
    return require_source_model_id(dict(model_info))


def _build_model_context_with_parameters(
    task: Task,
    model_info: Mapping[str, JSONValue],
    parameters: Mapping[str, JSONValue],
) -> ModelContext:
    plugin_raw = coerce_plugin_name(dict(model_info))
    if plugin_raw is None:
        raise StateError("Model info missing plugin.")
    universal_id = resolve_model_universal_id(task, model_info)
    model_path_value = model_info.get("path")
    model_path = model_path_value if isinstance(model_path_value, str) else None
    provider_id = get_model_provider_id(model_info)
    provider_details: JSONDict | None = None
    if provider_id is not None:
        provider_details = {
            "provider_id": provider_id,
            "revision": model_info.get("provider_revision"),
        }
    return ModelContext(
        universal_id=universal_id,
        source_model_id=resolve_model_source_id(model_info),
        plugin=plugin_raw,
        model_path=model_path,
        parameters=dict(parameters),
        provider_details=provider_details,
    )


def build_model_context(task: Task, model_info: Mapping[str, JSONValue]) -> ModelContext:
    context = task.require_orchestration_context()
    effective_parameters = resolve_context_effective_parameters(context)
    return _build_model_context_with_parameters(task, model_info, effective_parameters)


def build_startup_model_context(task: Task, model_info: Mapping[str, JSONValue]) -> ModelContext:
    context = task.require_orchestration_context()
    startup_parameters = resolve_context_startup_parameters(context)
    startup = _build_model_context_with_parameters(task, model_info, startup_parameters)
    startup.artifact_evidence = image_artifact_evidence(model_info)
    return startup


async def write_task_configuration_log(
    task: Task,
    model_info: Mapping[str, JSONValue],
    *,
    param_manager: ParameterManagerProtocol,
    tool_name_extractor: Callable[[list[JSONValue]], list[str]],
    logger: TraceLogger,
) -> None:
    context = task.require_orchestration_context()
    event = context.event
    trace_id = task.task_id
    if event is not None:
        trace_id_value = event.context.trace_id
        if isinstance(trace_id_value, str) and trace_id_value:
            trace_id = trace_id_value
    plugin_value = coerce_plugin_name(dict(model_info))
    if plugin_value is None:
        raise StateError("Model info missing plugin.")
    plugin_name = plugin_value
    model_id = resolve_model_source_id(model_info)
    image_execution = resolve_task_image_execution(task)
    if image_execution is not None:
        require_accepted_image_parameters(context)
        logger.info(
            "Accepted image configuration. task_id=%s model=%s profile=%s",
            task.task_id,
            image_execution.snapshot.universal_id,
            image_execution.snapshot.binding.parameter_profile_id,
        )
        return
    final_params = resolve_context_effective_parameters(context)
    tool_count = 0
    if isinstance(final_params, dict):
        tools_value = final_params.get("tools")
        if isinstance(tools_value, list):
            tool_count = len(tool_name_extractor(tools_value))
    startup_params, inference_params, _fingerprint = (
        await classify_parameters_and_build_fingerprint(
            param_manager=param_manager,
            plugin_name=plugin_name,
            parameter_values=final_params,
        )
    )
    schema_snapshot = await param_manager.get_parameter_schema_snapshot(plugin_name)

    def render_value(name: str, value: JSONValue) -> str:
        if name == "tools" and isinstance(value, list):
            return f"{len(tool_name_extractor(value))} tool(s)"
        if name == SOAI_OPENAI_CUSTOM_REQUEST_FIELDS_PARAMETER:
            return summarize_openai_request_customization_for_log(value)
        return redact_value(name, value)

    log_inference_configuration(
        logger,
        plugin=plugin_name,
        model=model_id,
        trace_id=trace_id,
        startup={name: render_value(name, value) for name, value in startup_params.items()},
        inference={name: render_value(name, value) for name, value in inference_params.items()},
        request_details={"Tools in request": tool_count},
        schema=schema_snapshot,
    )
