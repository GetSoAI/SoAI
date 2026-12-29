"""SoAI - WebUI chat prompt augmentation helpers [backend/features/api/runtime/chat_prompt_augmentation.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.openai.content_text_coercion import coerce_openai_content_text
from features.api.runtime.content_preview_feedback import (
    build_content_preview_feedback_system_message,
)
from features.api.runtime.preview_contract_capability_message import (
    build_preview_contract_capability_system_message,
)
from features.api.runtime.preview_contract_feedback import (
    build_preview_contract_feedback_system_message,
)
from features.api.runtime.preview_contract_persisted_feedback import (
    resolve_latest_persisted_preview_contract_feedback,
)
from features.api.runtime.preview_request_intent import (
    PreviewRequest,
    resolve_explicit_preview_request,
)

if TYPE_CHECKING:
    from core.types.json import JSONDict
    from features.api.runtime.content_preview_feedback import ContentPreviewFeedback
    from features.api.runtime.preview_contract_persisted_feedback import (
        PreviewContractFeedback,
    )

__all__ = (
    "build_webui_chat_extra_system_messages",
    "request_requires_preview_contract",
    "resolve_requested_preview",
)

_PREVIEW_CONTRACT_REQUIREMENT_TAG = "<soai_preview_contract>"


def request_requires_preview_contract(request_json: JSONDict) -> bool:
    return resolve_requested_preview(request_json) is not None


def resolve_requested_preview(request_json: JSONDict) -> PreviewRequest | None:
    messages_value = request_json.get("messages")
    if not isinstance(messages_value, list):
        return None
    latest_user_text: str | None = None
    system_requires_preview = False
    for entry in reversed(messages_value):
        if not isinstance(entry, dict):
            continue
        role = entry.get("role")
        if role == "user" and latest_user_text is None:
            latest_user_text = coerce_openai_content_text(entry.get("content")).strip()
        if role != "system":
            continue
        content_value = entry.get("content")
        content = content_value.strip() if isinstance(content_value, str) else ""
        if content.startswith(_PREVIEW_CONTRACT_REQUIREMENT_TAG):
            system_requires_preview = True
    intent = resolve_explicit_preview_request(latest_user_text) if latest_user_text else None
    return intent or (PreviewRequest(1) if system_requires_preview else None)


def build_webui_chat_extra_system_messages(
    *,
    persisted_messages: list[JSONDict],
    content_preview_feedback: ContentPreviewFeedback | None,
    preview_contract_feedback: PreviewContractFeedback | None,
    assistant_turn_at_ms: int,
) -> tuple[str, ...]:
    system_messages: list[str] = []
    system_messages.append(build_preview_contract_capability_system_message())
    if content_preview_feedback is not None:
        system_message = build_content_preview_feedback_system_message(content_preview_feedback)
        if isinstance(system_message, str) and system_message.strip():
            system_messages.append(system_message)
    resolved_preview_contract_feedback = (
        preview_contract_feedback
        if preview_contract_feedback is not None
        else resolve_latest_persisted_preview_contract_feedback(
            messages=persisted_messages,
            before_timestamp_exclusive=assistant_turn_at_ms,
        )
    )
    if resolved_preview_contract_feedback is not None:
        system_message = build_preview_contract_feedback_system_message(
            resolved_preview_contract_feedback,
        )
        if isinstance(system_message, str) and system_message.strip():
            system_messages.append(system_message)
    return tuple(system_messages)
