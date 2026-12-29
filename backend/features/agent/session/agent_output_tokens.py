"""SoAI - Agent output token cap resolution [backend/features/agent/session/agent_output_tokens.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.errors.exceptions import ValidationError
from core.openai.context_overflow_validation import ContextOverflowValidation
from core.openai.output_token_cap import resolve_output_token_cap
from core.openai.token_accounting import PromptOccupancy
from core.validation.strict_numbers import require_positive_int_strict

if TYPE_CHECKING:
    from core.agent.settings_types import AgentSettings
    from core.types.json import JSONDict

__all__ = (
    "has_explicit_agent_output_token_cap",
    "resolve_agent_output_token_limit",
)


def has_explicit_agent_output_token_cap(request_json: JSONDict) -> bool:
    return resolve_output_token_cap(request_json) is not None


def resolve_agent_output_token_limit(
    *,
    request_json: JSONDict,
    agent_settings: AgentSettings,
    usable_context_tokens: int,
    prompt_occupancy: PromptOccupancy,
) -> int:
    resolved_context_tokens = require_positive_int_strict(
        usable_context_tokens,
        error_message="Agent output token limit requires a resolved positive context window.",
    )
    if prompt_occupancy.capped:
        raise ValidationError(
            "Prompt token counting reached its limit and cannot verify model context capacity.",
            details={"capped_reason": prompt_occupancy.capped_reason},
        )
    if prompt_occupancy.prompt_tokens >= resolved_context_tokens:
        overflow = ContextOverflowValidation(
            requested_tokens=prompt_occupancy.prompt_tokens + 1,
            available_tokens=resolved_context_tokens,
            model=None,
        )
        raise ValidationError(overflow.message, details=overflow.to_details())
    resolved_cap = int(agent_settings.max_output_tokens)
    resolved_cap = min(resolved_cap, resolved_context_tokens)
    user_cap = resolve_output_token_cap(request_json)
    if user_cap is not None:
        resolved_cap = min(resolved_cap, int(user_cap))
    remaining_tokens = resolved_context_tokens - prompt_occupancy.prompt_tokens
    resolved_cap = min(resolved_cap, remaining_tokens)
    return max(0, int(resolved_cap))
