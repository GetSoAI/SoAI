"""SoAI - Final agent streaming outcome chronology [backend/features/agent/runtime/streaming_inference_outcome_chronology.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from core.tool_calls.chronology import bound_required_chronology_anchor
from core.validation.integers import is_strict_int

if TYPE_CHECKING:
    from core.types.json import JSONDict
    from features.agent.internal_protocols import AgentStreamingInferenceOutcome

__all__ = ("align_outcome_to_final_visible_text",)


def align_outcome_to_final_visible_text(
    outcome: AgentStreamingInferenceOutcome,
    final_text: str,
    *,
    include_thinking: bool = True,
) -> AgentStreamingInferenceOutcome:
    visible_text_chars = len(final_text)
    thinking_text_chars = outcome.thinking_text_chars if include_thinking else 0
    changed = (
        outcome.visible_text_chars != visible_text_chars
        or outcome.thinking_text_chars != thinking_text_chars
    )
    if not outcome.tool_calls and not changed:
        return outcome
    content_upper_bound = outcome.content_index_base + visible_text_chars
    bounds: tuple[tuple[str, int], ...] = (("content_index_before", content_upper_bound),)
    if not include_thinking:
        bounds = (*bounds, ("thinking_index_before", outcome.thinking_index_base))
    aligned_tool_calls: list[JSONDict] = []
    for tool_call in outcome.tool_calls:
        aligned_tool_call = dict(tool_call)
        for field, upper_bound in bounds:
            anchor = aligned_tool_call.get(field)
            if not is_strict_int(anchor):
                continue
            bounded = bound_required_chronology_anchor(anchor, field, upper_bound=upper_bound)
            if bounded != anchor:
                aligned_tool_call[field] = bounded
                changed = True
        aligned_tool_calls.append(aligned_tool_call)
    if not changed:
        return outcome
    return replace(
        outcome,
        tool_calls=aligned_tool_calls,
        visible_text_chars=visible_text_chars,
        thinking_text_chars=thinking_text_chars,
    )
