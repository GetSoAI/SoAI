"""SoAI - Client intent for Chat input admission [backend/core/conversations/chat_input_intent.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from core.types.json import JSONDict, JSONValue


__all__ = ("ChatInputIntent",)


@dataclass(frozen=True, slots=True)
class ChatInputIntent:
    input_type: str
    text: str | None
    prompt_history_text: str | None
    attachment_content: list[JSONValue]
    fallback_to_prompt: bool
    source_metadata: JSONDict
    steering_target_request_id: str | None = None
