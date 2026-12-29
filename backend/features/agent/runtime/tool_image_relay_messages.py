"""SoAI - Internal tool-image relay prompt messages [backend/features/agent/runtime/tool_image_relay_messages.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.agent.compaction_budget_errors import ContextBudgetUnavailableError
from core.concurrency.deadlines import deadline_after
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.errors.exceptions import SoAIError
from core.files.inline_image_preparation import (
    DEFAULT_PROMPT_RELAY_IMAGE_MAX_PIXELS,
)
from core.media.vision_animation_budget import VisionAnimationBudget
from core.media.vision_encoded_allowance import (
    VisionEncodedAllowance,
    record_vision_encoded_allowance,
)
from core.media.vision_image_policy import register_prepared_vision_policies
from core.openai.image_format_variants import collect_inline_image_references
from core.openai.internal_message_metadata import (
    SOAI_MESSAGE_TYPE_FIELD,
    TOOL_IMAGE_RELAY_MESSAGE_TYPE,
    is_tool_image_relay_message,
)
from core.openai.token_accounting import count_prompt_occupancy_async
from features.agent.runtime.tool_image_payloads import (
    build_tool_image_parts,
    collect_tool_image_payloads_from_results,
    inspection_notice,
)
from features.agent.runtime.tool_image_preparation import prepare_tool_image
from features.agent.runtime.tool_schema_disclosure import prepare_provider_request

if TYPE_CHECKING:
    from core.logging.protocols import LoggerProtocol
    from core.media.vision_preparation_async import VisionPreparationResources
    from core.openai.token_counter import PromptTokenCounter
    from core.openai.token_estimation_profile import TokenEstimationProfile
    from core.runtime.request_context import RequestContext
    from core.types.json import JSONDict, JSONValue

__all__ = (
    "TOOL_IMAGE_RELAY_MESSAGE_TYPE",
    "build_tool_image_relay_message",
    "build_tool_image_relay_message_for_prompt",
    "has_tool_image_relay_message",
    "is_tool_image_relay_message",
)


def has_tool_image_relay_message(message_history: list[JSONDict]) -> bool:
    for message in message_history:
        content = message.get("content")
        if (
            is_tool_image_relay_message(message)
            and isinstance(content, list)
            and any(isinstance(part, dict) and part.get("type") == "image_url" for part in content)
        ):
            return True
    return False


def build_tool_image_relay_message(content: list[JSONDict]) -> JSONDict:
    return {
        "role": "user",
        "content": list(content),
        SOAI_MESSAGE_TYPE_FIELD: TOOL_IMAGE_RELAY_MESSAGE_TYPE,
    }


async def build_tool_image_relay_message_for_prompt(
    *,
    resources: VisionPreparationResources,
    context: RequestContext,
    relay_enabled: bool = True,
    logger: LoggerProtocol,
    prompt_token_counter: PromptTokenCounter,
    base_request_payload: JSONDict,
    message_history: list[JSONDict],
    pending_messages: list[JSONDict],
    tool_calls: list[JSONDict],
    tool_results: list[JSONValue],
    max_prompt_tokens: int | None,
    max_encoded_chars: int,
    token_estimation_profile: TokenEstimationProfile,
    max_pixels: int = DEFAULT_PROMPT_RELAY_IMAGE_MAX_PIXELS,
) -> JSONDict | None:
    payloads = collect_tool_image_payloads_from_results(tool_calls, tool_results)
    if not payloads:
        return None
    omitted: list[JSONDict] = []
    included_parts: list[JSONDict] = []
    animation_budget = VisionAnimationBudget(remaining_encoded_chars=max_encoded_chars)
    for payload in payloads:
        if not relay_enabled or max_prompt_tokens is None:
            omitted.append(
                inspection_notice(
                    payload,
                    (
                        "Image relay is disabled."
                        if not relay_enabled
                        else "The prompt token budget is unavailable."
                    ),
                )
            )
            continue
        remaining_encoded_chars = await _resolve_remaining_image_encoded_chars(
            logger=logger,
            prompt_token_counter=prompt_token_counter,
            base_request_payload=base_request_payload,
            message_history=message_history,
            pending_messages=pending_messages,
            included_parts=included_parts,
            max_prompt_tokens=max_prompt_tokens,
            max_encoded_chars=max_encoded_chars,
            token_estimation_profile=token_estimation_profile,
        )
        if remaining_encoded_chars <= 0:
            omitted.append(inspection_notice(payload, "The prompt image budget is exhausted."))
            continue

        deadline = deadline_after(30)
        try:
            prepared = await prepare_tool_image(
                payload,
                resources=resources,
                context=context,
                maximum_encoded_chars=remaining_encoded_chars,
                maximum_pixels=max_pixels,
                animation_budget=animation_budget,
                deadline=deadline,
            )
            labeled_parts = await run_joined_thread_call(
                build_tool_image_parts,
                payload,
                prepared.vision,
                task_name="tool-image-parts",
                pool=resources.pool,
                admission_deadline=deadline,
                retain_resources_until_complete=True,
                preserve_cancellation_requests=True,
            )
        except TimeoutError:
            omitted.append(
                inspection_notice(payload, "Image preparation timed out waiting for capacity.")
            )
            continue
        except SoAIError:
            omitted.append(inspection_notice(payload, "Image decoding or preparation failed."))
            continue
        candidate_message = build_tool_image_relay_message(included_parts + labeled_parts)
        candidate_payload = dict(base_request_payload)
        candidate_payload["messages"] = (
            list(message_history) + list(pending_messages) + [candidate_message]
        )
        occupancy = await count_prompt_occupancy_async(
            prompt_token_counter=prompt_token_counter,
            request_payload=await prompt_token_counter.run_blocking(
                prepare_provider_request, candidate_payload
            ),
            token_estimation_profile=token_estimation_profile,
        )
        if occupancy.capped:
            omitted.append(
                inspection_notice(payload, "Prompt token counting could not verify capacity.")
            )
            continue
        prompt_tokens = occupancy.prompt_tokens
        if prompt_tokens > max_prompt_tokens:
            omitted.append(
                inspection_notice(payload, "The image would exceed the prompt token budget.")
            )
            continue
        included_parts.extend(labeled_parts)
        animation_budget.accept(prepared.vision)
        if not prepared.reused:
            register_prepared_vision_policies(
                context.vision_image_policies,
                prepared.vision,
                prepared.options,
                encoded_allowances=context.vision_encoded_allowances,
            )
    if omitted:
        included_parts.extend(omitted)
        if max_prompt_tokens is not None:
            status_payload = dict(base_request_payload)
            status_payload["messages"] = (
                list(message_history)
                + list(pending_messages)
                + [build_tool_image_relay_message(included_parts)]
            )
            status_occupancy = await count_prompt_occupancy_async(
                prompt_token_counter=prompt_token_counter,
                request_payload=await prompt_token_counter.run_blocking(
                    prepare_provider_request, status_payload
                ),
                token_estimation_profile=token_estimation_profile,
            )
            if status_occupancy.capped or status_occupancy.prompt_tokens > max_prompt_tokens:
                raise ContextBudgetUnavailableError(
                    "The prompt cannot fit image inspection status. Increase the model context length or reduce conversation content."
                )
    if not included_parts:
        return None
    relay = build_tool_image_relay_message(included_parts)
    retained = [
        message
        for message in message_history + pending_messages + [relay]
        if is_tool_image_relay_message(message)
    ]
    urls = tuple(
        reference.url
        for reference in collect_inline_image_references({"messages": retained})
        if reference.url.startswith("data:")
    )
    if urls:
        allowance = await run_joined_thread_call(
            VisionEncodedAllowance.from_urls,
            urls,
            max_encoded_chars,
            task_name="tool-image-encoded-allowance",
            pool=resources.pool,
            admission_deadline=deadline_after(30),
            retain_resources_until_complete=True,
            preserve_cancellation_requests=True,
        )
        record_vision_encoded_allowance(context.vision_encoded_allowances, allowance)
    return relay


async def _resolve_remaining_image_encoded_chars(
    *,
    logger: LoggerProtocol,
    prompt_token_counter: PromptTokenCounter,
    base_request_payload: JSONDict,
    message_history: list[JSONDict],
    pending_messages: list[JSONDict],
    included_parts: list[JSONDict],
    max_prompt_tokens: int,
    max_encoded_chars: int,
    token_estimation_profile: TokenEstimationProfile,
) -> int:
    current_payload = dict(base_request_payload)
    current_messages = list(message_history) + list(pending_messages)
    if included_parts:
        current_messages.append(build_tool_image_relay_message(included_parts))
    current_payload["messages"] = current_messages
    occupancy = await count_prompt_occupancy_async(
        prompt_token_counter=prompt_token_counter,
        request_payload=await prompt_token_counter.run_blocking(
            prepare_provider_request, current_payload
        ),
        token_estimation_profile=token_estimation_profile,
    )
    if occupancy.capped:
        logger.warning(
            "Stopped tool image relay inclusion because prompt token counting capped (reason=%s).",
            occupancy.capped_reason,
        )
        return 0
    if occupancy.prompt_tokens >= max_prompt_tokens:
        return 0
    retained_chars = 0
    for message in current_messages:
        content = message.get("content")
        if not is_tool_image_relay_message(message) or not isinstance(content, list):
            continue
        for part in content:
            if not isinstance(part, dict) or part.get("type") != "image_url":
                continue
            image = part.get("image_url")
            url = image.get("url") if isinstance(image, dict) else None
            if isinstance(url, str) and url.startswith("data:") and ";base64," in url:
                retained_chars += len(url.partition(";base64,")[2])
    return max(0, max_encoded_chars - retained_chars)
