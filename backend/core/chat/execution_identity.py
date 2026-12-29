"""SoAI - Durable Chat execution request identity [backend/core/chat/execution_identity.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.validation.strings import coerce_optional_trimmed_str

if TYPE_CHECKING:
    from core.types.json import JSONValue

__all__ = (
    "agent_turn_stop_request_id",
    "comparison_execution_request_id",
    "execution_owns_request",
    "resolve_conversation_input_request_id",
)


def agent_turn_stop_request_id(turn_id: str) -> str:
    return f"agent-turn:{turn_id}"


def resolve_conversation_input_request_id(
    input_id: str, stored_request_id: JSONValue = None
) -> str:
    return coerce_optional_trimmed_str(stored_request_id) or f"chat_{input_id}"


def comparison_execution_request_id(request_id: str) -> str | None:
    execution_request_id, separator, variant_index = request_id.rpartition(":variant:")
    if execution_request_id and separator and variant_index.isascii() and variant_index.isdigit():
        return execution_request_id
    return None


def execution_owns_request(execution_request_id: str, request_id: str) -> bool:
    return request_id == execution_request_id or (
        comparison_execution_request_id(request_id) == execution_request_id
    )
