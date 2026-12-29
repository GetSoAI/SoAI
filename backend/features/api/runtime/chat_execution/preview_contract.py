"""SoAI - Prepared chat preview contract validation [backend/features/api/runtime/chat_execution/preview_contract.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING

from core.preview_contract.preview_contract import PreviewContractOutputValidationResult
from features.api.runtime.chat_prompt_augmentation import (
    request_requires_preview_contract,
    resolve_requested_preview,
)
from features.api.runtime.preview_contract_output_validation import (
    validate_preview_contract_output,
)

if TYPE_CHECKING:
    from core.state.access import AccessAction
    from core.types.json import JSONDict
    from features.api.runtime.container.types import ApiDependencies
    from features.assistant_timeline.models import AssistantTimelineRuntime

__all__ = (
    "build_non_agent_preview_output_validator",
    "build_preview_contract_validation_callback",
)


def build_preview_contract_validation_callback(
    *,
    api_dependencies: ApiDependencies,
    runtime: AssistantTimelineRuntime,
    request_json: JSONDict,
    access_actions: frozenset[AccessAction] | None = frozenset(),
) -> Callable[[str], Awaitable[PreviewContractOutputValidationResult]]:
    preview_request = resolve_requested_preview(request_json)

    async def validate_visible_assistant_output(
        assistant_text: str,
    ) -> PreviewContractOutputValidationResult:
        if preview_request is None:
            return PreviewContractOutputValidationResult(
                compliant=True,
                resolved_text=assistant_text,
                retry_detail=None,
                reason_code=None,
                repair_attempted=False,
                repair_succeeded=False,
            )
        return await validate_preview_contract_output(
            api_dependencies,
            conv_id=runtime.conv_id,
            user_id=int(runtime.user_id),
            assistant_text=assistant_text,
            expected_preview_count=preview_request.count,
            expected_image_count=preview_request.image_count,
            expected_workspace_file_count=preview_request.workspace_file_count,
            expected_workspace_image_count=preview_request.workspace_image_count,
            allow_plain_urls=preview_request.allow_plain_urls,
            access_actions=access_actions,
        )

    return validate_visible_assistant_output


def build_non_agent_preview_output_validator(
    *,
    api_dependencies: ApiDependencies,
    runtime: AssistantTimelineRuntime,
    request_json: JSONDict,
    access_actions: frozenset[AccessAction] | None = frozenset(),
) -> Callable[[str], Awaitable[PreviewContractOutputValidationResult]] | None:
    if not request_requires_preview_contract(request_json):
        return None

    return build_preview_contract_validation_callback(
        api_dependencies=api_dependencies,
        runtime=runtime,
        request_json=request_json,
        access_actions=access_actions,
    )
