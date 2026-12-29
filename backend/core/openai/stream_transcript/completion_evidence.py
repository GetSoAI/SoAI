"""SoAI - Observed OpenAI assistant completion evidence [backend/core/openai/stream_transcript/completion_evidence.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass

from core.openai.stream_transcript.payload_segments import iter_text_segments_from_payload
from core.types.json import JSONDict, JSONValue
from core.validation.integers import is_strict_int

__all__ = (
    "CompletionEvidence",
    "ObservedAssistantMessage",
    "ObservedCompletion",
    "observe_assistant_message",
    "observe_unary_chat_completion",
    "observe_unary_responses_completion",
)


@dataclass(frozen=True, slots=True)
class CompletionEvidence:
    finish_reason: str | None
    refused: bool
    tool_calls: bool
    invalid: bool
    settled_empty: bool = False

    @property
    def is_normal(self) -> bool:
        return self.finish_reason == "stop" and not (
            self.refused or self.tool_calls or self.invalid
        )


@dataclass(frozen=True, slots=True)
class ObservedAssistantMessage:
    text: str
    refused: bool
    tool_calls: bool
    invalid: bool


def _has_value(value: JSONValue) -> bool:
    return value not in (None, "", [], {})


def observe_assistant_message(message: JSONDict) -> ObservedAssistantMessage:
    content = message.get("content")
    refused = _has_value(message.get("refusal"))
    tools = _has_value(message.get("tool_calls")) or _has_value(message.get("function_call"))
    role = message.get("role")
    invalid = role not in (None, "assistant") or _has_value(message.get("audio"))
    if isinstance(content, list):
        for part in content:
            if not isinstance(part, dict):
                invalid = True
                continue
            part_type = part.get("type")
            if part_type == "refusal":
                refused = True
            elif part_type not in (
                "text",
                "output_text",
                "thinking",
                "reasoning",
                "reasoning_text",
            ):
                invalid = True
            elif part_type in ("text", "output_text") and not isinstance(part.get("text"), str):
                invalid = True
    elif content is not None and not isinstance(content, str):
        invalid = True
    text = "".join(
        segment.text
        for segment in iter_text_segments_from_payload(content)
        if segment.channel == "visible"
    )
    return ObservedAssistantMessage(text, refused, tools, invalid)


def observe_unary_chat_completion(result: JSONDict) -> tuple[CompletionEvidence, str]:
    choices = result.get("choices")
    if not isinstance(choices, list) or len(choices) != 1 or not isinstance(choices[0], dict):
        return CompletionEvidence(None, False, False, True), ""
    choice = choices[0]
    finish = choice.get("finish_reason")
    message = choice.get("message")
    index = choice.get("index")
    if not is_strict_int(index) or index != 0 or not isinstance(message, dict):
        return CompletionEvidence(None, False, False, True), ""
    observed = observe_assistant_message(message)
    return (
        CompletionEvidence(
            finish if isinstance(finish, str) else None,
            observed.refused,
            observed.tool_calls,
            observed.invalid or _has_value(choice.get("tool_calls")),
        ),
        observed.text,
    )


def observe_unary_responses_completion(result: JSONDict) -> tuple[CompletionEvidence, str]:
    output = result.get("output")
    if not isinstance(output, list):
        return CompletionEvidence(None, False, False, True), ""
    refused = False
    tools = False
    invalid = False
    messages: list[str] = []
    for item in output:
        if not isinstance(item, dict):
            invalid = True
            continue
        item_type = item.get("type")
        if item_type == "reasoning":
            continue
        if item_type == "function_call":
            tools = True
            continue
        if item_type != "message" or item.get("status") != "completed":
            invalid = True
            continue
        observed = observe_assistant_message(item)
        refused |= observed.refused
        tools |= observed.tool_calls
        invalid |= observed.invalid or item.get("role") != "assistant"
        messages.append(observed.text)
    finish = "stop" if result.get("status") == "completed" else None
    return (
        CompletionEvidence(
            finish,
            refused,
            tools,
            invalid or len(messages) != 1,
            finish == "stop" and not messages and not (refused or tools or invalid),
        ),
        messages[0] if len(messages) == 1 else "",
    )


@dataclass(frozen=True, slots=True)
class ObservedCompletion:
    evidence: CompletionEvidence
    text: str
    payload: JSONDict
