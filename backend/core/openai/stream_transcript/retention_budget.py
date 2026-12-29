"""SoAI - Bounded stream retention accounting for agent transcripts [backend/core/openai/stream_transcript/retention_budget.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, NoReturn

from core.errors.exceptions import ModelOutputContractError, ValidationError
from core.serialization.json import serialize_json_compact_stable
from core.types.json import is_json_dict
from core.validation.integers import is_strict_int

if TYPE_CHECKING:
    from core.types.json import JSONDict, JSONValue

__all__ = (
    "OpenAIStreamRetentionBudget",
    "OpenAIStreamRetentionExceededError",
    "OpenAIStreamRetentionLimits",
)

_LIMIT_FIELDS = ("maximum_bytes", "maximum_fragments", "maximum_tool_calls", "maximum_choices")
_RETENTION_EXCEEDED_MESSAGE = (
    "The model output exceeded the agent stream size limit, so it was stopped and its "
    "incomplete tool calls were not executed. Ask for a shorter answer or split the task."
)


class OpenAIStreamRetentionExceededError(ModelOutputContractError):
    __slots__ = ()


@dataclass(frozen=True, slots=True)
class OpenAIStreamRetentionLimits:
    maximum_bytes: int
    maximum_fragments: int
    maximum_tool_calls: int
    maximum_choices: int

    def __post_init__(self) -> None:
        for value in (
            self.maximum_bytes,
            self.maximum_fragments,
            self.maximum_tool_calls,
            self.maximum_choices,
        ):
            if not is_strict_int(value) or value <= 0:
                raise ValidationError("Stream retention limits must be positive integers.")

    def to_dict(self) -> JSONDict:
        return {
            "maximum_bytes": self.maximum_bytes,
            "maximum_fragments": self.maximum_fragments,
            "maximum_tool_calls": self.maximum_tool_calls,
            "maximum_choices": self.maximum_choices,
        }

    @classmethod
    def from_dict(cls, value: JSONValue) -> OpenAIStreamRetentionLimits:
        if not is_json_dict(value) or set(value) != set(_LIMIT_FIELDS):
            raise ValidationError("Stream retention limits are malformed.")
        maximum_bytes, maximum_fragments, maximum_tool_calls, maximum_choices = (
            value[name] for name in _LIMIT_FIELDS
        )
        if not (
            is_strict_int(maximum_bytes)
            and is_strict_int(maximum_fragments)
            and is_strict_int(maximum_tool_calls)
            and is_strict_int(maximum_choices)
        ):
            raise ValidationError("Stream retention limits must be positive integers.")
        return cls(maximum_bytes, maximum_fragments, maximum_tool_calls, maximum_choices)


class OpenAIStreamRetentionBudget:
    __slots__ = ("_bytes", "_choices", "_fragments", "_limits", "_tool_calls")

    def __init__(self, limits: OpenAIStreamRetentionLimits | None) -> None:
        self._limits = limits
        self._bytes = 0
        self._fragments = 0
        self._tool_calls = 0
        self._choices = 0

    def _exceed(self, limit: str) -> NoReturn:
        error = OpenAIStreamRetentionExceededError(
            f"Agent stream retention exceeded its {limit} limit.", details={"limit": limit}
        )
        error.public_message = _RETENTION_EXCEEDED_MESSAGE
        error.public_details = {"reason": "model_output_retention_exceeded"}
        raise error

    def reserve_fragment(self) -> None:
        if self._limits is None:
            return
        if self._fragments >= self._limits.maximum_fragments:
            self._exceed("fragment")
        self._fragments += 1

    def reserve_choice(self) -> None:
        if self._limits is None:
            return
        if self._choices >= self._limits.maximum_choices:
            self._exceed("choice")
        self._choices += 1

    def reserve_tool_call(self) -> None:
        if self._limits is None:
            return
        if self._tool_calls >= self._limits.maximum_tool_calls:
            self._exceed("tool_call")
        self._tool_calls += 1

    def reserve_text(self, *values: str | None) -> None:
        if self._limits is None:
            return
        self._reserve_bytes(sum(len(value.encode("utf-8")) for value in values if value))

    def reserve_json(self, value: JSONValue) -> None:
        if self._limits is None:
            return
        self._reserve_bytes(len(serialize_json_compact_stable(value).encode("utf-8")))

    def _reserve_bytes(self, size: int) -> None:
        if self._limits is not None and self._bytes + size > self._limits.maximum_bytes:
            self._exceed("byte")
        self._bytes += size
