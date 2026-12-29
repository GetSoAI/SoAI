"""SoAI - WebSocket chat token computed usage preview [backend/features/api/routes/system/events/websocket_chat_token_count/computed_usage_preview.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

from features.api.routes.system.events.websocket_chat_token_count.payloads import (
    enqueue_token_count_profile_result,
    token_count_result_delivery,
)
from features.api.runtime.context import require_request_context_instance
from features.openai.model_aware_prompt_tokens import (
    count_model_aware_prompt_occupancy,
)

if TYPE_CHECKING:
    from core.types.json import JSONDict
    from features.api.runtime.container.enqueue_warning_tracker import (
        EnqueueWarningTracker,
    )
    from features.api.runtime.context import ApiContext
    from features.api.streaming.websocket import WebsocketConnection

__all__ = ("enqueue_counted_usage_preview",)


async def enqueue_counted_usage_preview(
    *,
    api_context: ApiContext,
    connection: WebsocketConnection,
    enqueue_warning_tracker: EnqueueWarningTracker,
    conv_id: str,
    request_id: str,
    inference_request_json: JSONDict,
    compaction_warning: Literal["context_budget_unavailable"] | None,
) -> None:
    provider_coordinator = api_context.dependencies.model_provider_coordinator
    occupancy, runtime_profile = await count_model_aware_prompt_occupancy(
        config=api_context.dependencies.config,
        prompt_token_counter=api_context.dependencies.prompt_token_counter,
        request_payload=inference_request_json,
        preview_first_turn=True,
        model_resolution_service=api_context.dependencies.model_resolution_service,
        model_information_service=api_context.dependencies.model_information_service,
        model_parameter_service=api_context.dependencies.model_parameter_service,
        provider_get_external=provider_coordinator.provider_get_external,
        plugin_manager=api_context.dependencies.plugin_manager,
        virtual_model_get=api_context.dependencies.model_virtual_model_service.virtual_model_get,
        orchestrator_lifecycle=api_context.dependencies.orchestrator_lifecycle,
        chat_template_role_policy_resolver=api_context.dependencies.chat_template_role_policy_resolver,
        request_context=require_request_context_instance(connection.request),
    )
    delivery = token_count_result_delivery(connection, enqueue_warning_tracker, conv_id, request_id)
    enqueue_token_count_profile_result(
        delivery,
        occupancy,
        runtime_profile,
        "prompt",
        compaction_warning=compaction_warning,
    )
