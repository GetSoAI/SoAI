"""SoAI - Safe translation invocation provenance [backend/core/translation/provenance.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from core.errors.exceptions import ValidationError
from core.types.json import JSONDict, JSONValue, is_json_dict
from core.validation.integers import is_non_negative_strict_int

__all__ = ("TranslationInvocationProvenance",)


@dataclass(frozen=True, slots=True)
class TranslationInvocationProvenance:
    batch_index: int
    thinking: Literal["off", "on", "unknown"]
    role_policy: str | None
    finish_reason: str | None
    prompt_tokens: int | None
    completion_tokens: int | None
    elapsed_ms: int | None
    response_observed: bool = True

    def to_dict(self) -> JSONDict:
        return {
            "batch_index": self.batch_index,
            "thinking": self.thinking,
            "role_policy": self.role_policy,
            "finish_reason": self.finish_reason,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "inference_duration_ms": self.elapsed_ms,
            "response_observed": self.response_observed,
        }

    @classmethod
    def from_dict(cls, value: JSONValue) -> TranslationInvocationProvenance:
        if not is_json_dict(value) or set(value) != {
            "batch_index",
            "thinking",
            "role_policy",
            "finish_reason",
            "prompt_tokens",
            "completion_tokens",
            "inference_duration_ms",
            "response_observed",
        }:
            raise ValidationError("Invalid translation invocation provenance.")
        thinking = value["thinking"]
        policy = value["role_policy"]
        finish = value["finish_reason"]
        if (
            not isinstance(thinking, str)
            or thinking not in ("off", "on", "unknown")
            or (policy is not None and not isinstance(policy, str))
            or not isinstance(value["response_observed"], bool)
        ):
            raise ValidationError("Invalid translation invocation mode.")
        if finish is not None and not isinstance(finish, str):
            raise ValidationError("Invalid translation invocation finish.")
        batch = _optional_tokens(value["batch_index"])
        elapsed = _optional_tokens(value["inference_duration_ms"])
        if batch is None:
            raise ValidationError("Missing translation invocation measurement.")
        return cls(
            batch,
            "off" if thinking == "off" else "on" if thinking == "on" else "unknown",
            policy,
            finish,
            _optional_tokens(value["prompt_tokens"]),
            _optional_tokens(value["completion_tokens"]),
            elapsed,
            value["response_observed"],
        )


def _optional_tokens(value: JSONValue) -> int | None:
    if value is None:
        return None
    if not is_non_negative_strict_int(value):
        raise ValidationError("Invalid translation usage measurement.")
    return value
