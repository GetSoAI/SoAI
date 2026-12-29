"""SoAI - Model-target prompt token counting [backend/features/openai/model_prompt_token_targets.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.errors.exception_logging import log_handled_exception
from core.errors.exceptions import PayloadTooLargeError, ValidationError
from core.errors.recoverable_exceptions import RECOVERABLE_EXCEPTIONS
from core.logging.trace import get_logger
from core.models.model_context import ModelContext
from core.models.model_info_fields import (
    coerce_plugin_name,
    is_model_info_active_and_enabled,
    is_same_model_definition,
)
from core.models.parameter_request_overrides import extract_payload_request_overrides
from core.models.provider_backing import is_provider_backed_model
from core.models.source_identifier import require_source_model_id
from core.openai.chat_role_sets import OPENAI_PINNED_ROLES
from core.openai.chat_template_role_policy import (
    SOAI_CHAT_TEMPLATE_MAX_ROLE_PARAMETER,
    is_missing_user_query_rejection,
)
from core.openai.chat_template_role_policy_resolver import (
    ChatTemplateRolePolicyChoice,
    is_chat_template_role_policy_rejection,
)
from core.openai.token_accounting import PromptOccupancy
from core.plugins.prompt_token_counting import parse_plugin_prompt_token_count_result
from core.types.json import is_json_dict
from core.types.json_value import copy_json_dict

if TYPE_CHECKING:
    from core.models.protocols import ModelInformationServiceProtocol, ModelParameterServiceProtocol
    from core.openai.chat_template_role_policy_resolver import ChatTemplateRolePolicyResolver
    from core.orchestrator.protocols_lifecycle import (
        OrchestratorLifecycleProtocol,
        PluginStateProtocol,
    )
    from core.plugins.protocols import PluginManagerProtocol
    from core.plugins.protocols_instance import PluginInstanceProtocol
    from core.runtime.request_context import RequestContext
    from core.types.json import JSONDict

__all__ = ("ModelPromptCountTarget", "count_target_plugin_prompt_occupancy")

LOGGER_NAME = "SoAI.features.openai.model_prompt_token_targets"
OPERATION = "openai.prompt_tokens.plugin_count"
PLUGIN_COUNT_RECOVERABLE_EXCEPTIONS = RECOVERABLE_EXCEPTIONS + (PayloadTooLargeError,)


@dataclass(frozen=True, slots=True)
class ModelPromptCountTarget:
    universal_id: str
    model_info: JSONDict
    plugin_name: str


@dataclass(frozen=True, slots=True)
class PendingPromptCount:
    target: ModelPromptCountTarget
    model_context: ModelContext
    parameter_version: int
    model_load_time: float | None
    choice: ChatTemplateRolePolicyChoice
    occupancy: PromptOccupancy


def build_model_prompt_count_targets(
    universal_ids: tuple[str, ...],
    model_records: tuple[JSONDict, ...] | None,
) -> tuple[ModelPromptCountTarget, ...]:
    if model_records is None or len(universal_ids) != len(model_records):
        return ()
    targets: list[ModelPromptCountTarget] = []
    for universal_id, model_info in zip(universal_ids, model_records, strict=True):
        if not is_model_info_active_and_enabled(model_info):
            return ()
        plugin_name = coerce_plugin_name(model_info)
        if plugin_name is None:
            return ()
        targets.append(ModelPromptCountTarget(universal_id, model_info, plugin_name))
    return tuple(targets)


async def count_target_plugin_prompt_occupancy(
    *,
    target: ModelPromptCountTarget,
    overrides: JSONDict,
    plugin_payload: JSONDict,
    preview_first_turn: bool = False,
    request_payload: JSONDict,
    model_parameter_service: ModelParameterServiceProtocol,
    plugin_manager: PluginManagerProtocol,
    orchestrator_lifecycle: OrchestratorLifecycleProtocol,
    chat_template_role_policy_resolver: ChatTemplateRolePolicyResolver,
    request_context: RequestContext,
) -> PendingPromptCount | None:
    plugin = await plugin_manager.get_plugin_instance(target.plugin_name)
    if plugin is None or not plugin.SUPPORTS_PROMPT_TOKEN_COUNTING:
        return None
    states_before = await orchestrator_lifecycle.watchers.get_plugin_states_snapshot(
        {target.plugin_name},
    )
    state_before = states_before.get(target.plugin_name)
    if not _target_is_countable(target, state_before):
        return None
    model_context, parameter_version_before = await _build_model_context(
        request_payload=request_payload,
        overrides=overrides,
        target=target,
        model_parameter_service=model_parameter_service,
    )
    counted = await _count_with_role_policy_candidates(
        plugin=plugin,
        chat_template_role_policy_resolver=chat_template_role_policy_resolver,
        plugin_payload=plugin_payload,
        preview_first_turn=preview_first_turn,
        model_context=model_context,
        request_context=request_context,
        target=target,
    )
    if counted is None:
        return None
    result_payload, role_policy_choice, projected = counted
    result = parse_plugin_prompt_token_count_result(result_payload)
    if result.precision == "unsupported" or result.prompt_tokens is None:
        return None
    return PendingPromptCount(
        target,
        model_context,
        parameter_version_before,
        _model_load_time(state_before),
        role_policy_choice,
        PromptOccupancy(
            result.prompt_tokens,
            False,
            None,
            "exact" if not projected and result.precision == "exact" else "estimated",
        ),
    )


async def validate_prompt_counts(
    pending: list[PendingPromptCount],
    *,
    model_information_service: ModelInformationServiceProtocol,
    model_parameter_service: ModelParameterServiceProtocol,
    orchestrator_lifecycle: OrchestratorLifecycleProtocol,
) -> bool:
    if not pending:
        return True
    for count in pending:
        identity = count.target.universal_id
        _, version = await model_parameter_service.model_get_parameters_and_version(identity)
        model_info = await model_information_service.model_get_info(identity)
        if (
            version != count.parameter_version
            or model_info is None
            or not is_same_model_definition(model_info, count.target.model_info)
        ):
            return False
    states = await orchestrator_lifecycle.watchers.get_plugin_states_snapshot(
        {count.target.plugin_name for count in pending}
    )
    return all(
        _target_is_countable(count.target, states.get(count.target.plugin_name))
        and _model_load_time(states.get(count.target.plugin_name)) == count.model_load_time
        for count in pending
    )


async def remember_prompt_policies(
    pending: list[PendingPromptCount], resolver: ChatTemplateRolePolicyResolver
) -> None:
    for count in pending:
        if count.occupancy.precision == "exact" and count.choice.cacheable:
            await resolver.record_success(count.model_context, count.choice.policy)


async def _count_with_role_policy_candidates(
    *,
    plugin: PluginInstanceProtocol,
    chat_template_role_policy_resolver: ChatTemplateRolePolicyResolver,
    plugin_payload: JSONDict,
    preview_first_turn: bool = False,
    model_context: ModelContext,
    request_context: RequestContext,
    target: ModelPromptCountTarget,
) -> tuple[JSONDict, ChatTemplateRolePolicyChoice, bool] | None:
    try:
        choices = await chat_template_role_policy_resolver.resolve_candidate_policies(
            plugin_payload,
            model_context,
        )
    except ValidationError as exception:
        _log_plugin_count_failure(exception, target=target, request_context=request_context)
        return None
    index = 0
    preview_payload: JSONDict | None = None
    while index < len(choices):
        choice = choices[index]
        try:
            result_payload = await plugin.count_prompt_tokens(
                {
                    **(preview_payload or plugin_payload),
                    SOAI_CHAT_TEMPLATE_MAX_ROLE_PARAMETER: choice.policy,
                },
                request_context,
                model_context,
            )
        except PLUGIN_COUNT_RECOVERABLE_EXCEPTIONS as exception:
            if (
                preview_first_turn
                and preview_payload is None
                and not is_provider_backed_model(target.model_info)
                and is_missing_user_query_rejection(exception)
            ):
                preview_payload = _project_empty_tool_turn(plugin_payload)
                if preview_payload is not None:
                    continue
            if index + 1 < len(choices) and is_chat_template_role_policy_rejection(exception):
                index += 1
                continue
            _log_plugin_count_failure(
                exception,
                target=target,
                request_context=request_context,
                role_policy=choice.policy,
            )
            return None
        return result_payload, choice, preview_payload is not None
    return None


def _project_empty_tool_turn(plugin_payload: JSONDict) -> JSONDict | None:
    messages = plugin_payload.get("messages")
    if not plugin_payload.get("tools") or not isinstance(messages, list) or not messages:
        return None
    for message in messages:
        role = message.get("role") if isinstance(message, dict) else None
        if not isinstance(role, str) or role not in OPENAI_PINNED_ROLES:
            return None
    return {**plugin_payload, "messages": [*messages, {"role": "user", "content": ""}]}


def _log_plugin_count_failure(
    exception: Exception,
    *,
    target: ModelPromptCountTarget,
    request_context: RequestContext,
    role_policy: str | None = None,
) -> None:
    details: JSONDict = {"plugin_name": target.plugin_name, "universal_id": target.universal_id}
    if role_policy is not None:
        details["chat_template_role_policy"] = role_policy
    log_handled_exception(
        get_logger(LOGGER_NAME),
        exception,
        message="Plugin prompt token counting failed; using conservative estimation.",
        operation=OPERATION,
        trace_id=request_context.trace_id,
        details=details,
        level="debug",
    )


def _target_is_countable(
    target: ModelPromptCountTarget,
    plugin_state: PluginStateProtocol | None,
) -> bool:
    if is_provider_backed_model(target.model_info):
        return True
    if plugin_state is None:
        return False
    return plugin_state.loaded_model_universal_id == target.universal_id


def _model_load_time(plugin_state: PluginStateProtocol | None) -> float | None:
    return plugin_state.model_load_time if plugin_state is not None else None


async def _build_model_context(
    *,
    request_payload: JSONDict,
    overrides: JSONDict,
    target: ModelPromptCountTarget,
    model_parameter_service: ModelParameterServiceProtocol,
) -> tuple[ModelContext, int]:
    parameter_values, parameter_version = (
        await model_parameter_service.model_get_parameters_and_version(target.universal_id)
    )
    definitions = await model_parameter_service.model_get_parameter_definitions(target.universal_id)
    parameters = copy_json_dict(parameter_values)
    parameters.update(copy_json_dict(overrides))
    parameters.update(
        extract_payload_request_overrides(
            payload=request_payload,
            parameter_definitions=definitions,
            configured_parameters=parameters,
        ),
    )
    model_path_value = target.model_info.get("path")
    provider_details = target.model_info.get("provider_details")
    return (
        ModelContext(
            universal_id=target.universal_id,
            source_model_id=require_source_model_id(target.model_info),
            plugin=target.plugin_name,
            model_path=model_path_value if isinstance(model_path_value, str) else None,
            parameters=parameters,
            provider_details=(
                copy_json_dict(provider_details) if is_json_dict(provider_details) else None
            ),
        ),
        parameter_version,
    )
