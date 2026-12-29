"""SoAI - Text-generation endpoint execution eligibility [backend/core/openai/text_generation_eligibility.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from core.openai.capability_checks import (
    is_openai_capability_enabled,
    is_openai_model_capability_supported,
)
from core.openai.capability_evidence import OPENAI_CAPABILITY_EVIDENCE_KEY
from core.openai.effective_profile import (
    parse_openai_capability_enabled_overrides,
    parse_openai_capability_overrides,
)
from core.types.json import JSONValue

__all__ = (
    "TextGenerationExecutionEligibility",
    "is_openai_execution_capability_permitted",
    "is_instruction_text_execution_permitted",
    "resolve_text_generation_execution_eligibility",
)


@dataclass(frozen=True, slots=True)
class TextGenerationExecutionEligibility:
    chat_supported: bool
    responses_supported: bool
    responses_attempt_permitted: bool
    completion_fallback_permitted: bool
    completion_error_fallback_permitted: bool
    chat_template_attempt_permitted: bool

    def permits(self, endpoint: str) -> bool:
        if endpoint == "chat_completions":
            return (
                self.chat_supported
                or self.responses_attempt_permitted
                or self.completion_fallback_permitted
            )
        if endpoint == "responses":
            return self.responses_attempt_permitted
        return False


def resolve_text_generation_execution_eligibility(
    model_info: Mapping[str, JSONValue],
) -> TextGenerationExecutionEligibility:
    capabilities_value = model_info.get("openai_capabilities")
    capabilities: Mapping[str, JSONValue] = (
        capabilities_value if isinstance(capabilities_value, Mapping) else {}
    )
    transport_value = model_info.get("openai_transport_capabilities")
    transport: Mapping[str, JSONValue] = (
        transport_value if isinstance(transport_value, Mapping) else capabilities
    )
    transport_support = is_openai_capability_enabled(transport, "endpoints", "responses")
    completion_transport_support = is_openai_capability_enabled(
        transport, "endpoints", "completions"
    )
    overrides = model_info.get("openai_capabilities_overrides")
    disabled = parse_openai_capability_overrides(overrides)
    responses_disabled = "responses" in (disabled.get("endpoints") or set())
    enabled = parse_openai_capability_enabled_overrides(overrides)
    responses_enabled = "responses" in (enabled.get("endpoints") or set())
    evidence = model_info.get(OPENAI_CAPABILITY_EVIDENCE_KEY)
    endpoint_evidence = evidence.get("endpoints") if isinstance(evidence, Mapping) else None
    responses_evidence = (
        endpoint_evidence.get("responses") if isinstance(endpoint_evidence, Mapping) else None
    )
    chat_evidence = (
        endpoint_evidence.get("chat_completions")
        if isinstance(endpoint_evidence, Mapping)
        else None
    )
    status = responses_evidence.get("status") if isinstance(responses_evidence, Mapping) else None
    supported = is_openai_capability_enabled(capabilities, "endpoints", "responses")
    chat_supported = is_openai_capability_enabled(capabilities, "endpoints", "chat_completions")
    completions_supported = is_openai_capability_enabled(capabilities, "endpoints", "completions")
    completion_fallback_permitted = (
        completion_transport_support
        and completions_supported
        and not chat_supported
        and status == "unsupported"
        and isinstance(chat_evidence, Mapping)
        and chat_evidence.get("status") == "unsupported"
        and "chat_completions" not in (disabled.get("endpoints") or set())
    )
    completion_error_fallback_permitted = (
        completion_transport_support
        and completions_supported
        and "chat_completions" not in (disabled.get("endpoints") or set())
        and not (isinstance(chat_evidence, Mapping) and chat_evidence.get("status") == "supported")
    )
    permitted = (
        transport_support
        and not responses_disabled
        and (status != "unsupported" or responses_enabled)
        and (supported or status == "unknown")
    )
    return TextGenerationExecutionEligibility(
        chat_supported=chat_supported,
        responses_supported=permitted and supported and (status != "unknown" or responses_enabled),
        responses_attempt_permitted=permitted,
        completion_fallback_permitted=completion_fallback_permitted,
        completion_error_fallback_permitted=completion_error_fallback_permitted,
        chat_template_attempt_permitted=chat_supported
        or (
            completion_fallback_permitted
            and is_openai_capability_enabled(transport, "endpoints", "chat_completions")
        ),
    )


def is_openai_execution_capability_permitted(
    model_info: Mapping[str, JSONValue],
    capability: str,
) -> bool:
    if capability in ("chat_completions", "responses"):
        return resolve_text_generation_execution_eligibility(model_info).permits(capability)
    return is_openai_model_capability_supported(model_info, capability)


def is_instruction_text_execution_permitted(model_info: Mapping[str, JSONValue]) -> bool:
    if model_info.get("instruction_text_execution") is not True:
        return False
    eligibility = resolve_text_generation_execution_eligibility(model_info)
    return eligibility.chat_supported or eligibility.responses_attempt_permitted
