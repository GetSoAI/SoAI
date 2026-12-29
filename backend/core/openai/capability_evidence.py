"""SoAI - OpenAI capability evidence resolution from provider model metadata [backend/core/openai/capability_evidence.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.openai.capability_evidence_contract import (
    OpenAICapabilityEvidenceSource,
    OpenAICapabilityEvidenceStatus,
    normalize_openai_capability_evidence,
    openai_capability_tokens,
)
from core.openai.capability_taxonomy import (
    OpenAIChatFeature,
    OpenAIEndpoint,
    OpenAIModality,
)
from core.openai.effective_profile import (
    OPENAI_MODALITY_CHAT_FEATURE_LINKS,
    OPENAI_MODALITY_MEDIA_CAPABILITY_LINKS,
)

if TYPE_CHECKING:
    from core.types.json import JSONDict, JSONValue

__all__ = (
    "OPENAI_CAPABILITY_EVIDENCE_KEY",
    "OpenAICapabilityEvidenceSource",
    "OpenAICapabilityEvidenceStatus",
    "build_openai_model_capability_profile",
    "build_openai_model_unknown_defaults",
    "normalize_openai_capability_evidence",
)

OPENAI_CAPABILITY_EVIDENCE_KEY = "openai_capability_evidence"
_MODALITIES_CATEGORY = "modalities"
_CHAT_FEATURES_CATEGORY = "chat_features"
_ENDPOINTS_CATEGORY = "endpoints"


_COMPATIBILITY_DEFAULTS: frozenset[tuple[str, str]] = frozenset(
    {
        (_ENDPOINTS_CATEGORY, OpenAIEndpoint.CHAT_COMPLETIONS.value),
        (_CHAT_FEATURES_CATEGORY, OpenAIChatFeature.TOOL_CALLING.value),
        (_CHAT_FEATURES_CATEGORY, OpenAIChatFeature.PARALLEL_TOOL_CALLS.value),
        (_CHAT_FEATURES_CATEGORY, OpenAIChatFeature.STRUCTURED_OUTPUT.value),
        (_CHAT_FEATURES_CATEGORY, OpenAIChatFeature.JSON_SCHEMA.value),
    }
)
_PROVIDER_CAPABILITY_FIELDS: tuple[tuple[str, str, str], ...] = (
    ("completion_chat", _ENDPOINTS_CATEGORY, OpenAIEndpoint.CHAT_COMPLETIONS.value),
    ("function_calling", _CHAT_FEATURES_CATEGORY, OpenAIChatFeature.TOOL_CALLING.value),
    ("vision", _CHAT_FEATURES_CATEGORY, OpenAIChatFeature.VISION.value),
)
_PARAMETER_EVIDENCE: tuple[tuple[str, tuple[str, ...]], ...] = (
    (OpenAIChatFeature.TOOL_CALLING.value, ("tools", "tool_choice")),
    (OpenAIChatFeature.PARALLEL_TOOL_CALLS.value, ("parallel_tool_calls",)),
    (
        OpenAIChatFeature.STRUCTURED_OUTPUT.value,
        ("response_format", "structured_outputs", "structured_output"),
    ),
    (
        OpenAIChatFeature.JSON_SCHEMA.value,
        ("json_schema", "response_format_json_schema", "structured_outputs"),
    ),
)
_IMAGE_MODALITY_ALIAS = "image"


@dataclass(slots=True)
class _Evidence:
    status: OpenAICapabilityEvidenceStatus
    source: OpenAICapabilityEvidenceSource


def _source_strength(source: OpenAICapabilityEvidenceSource) -> int:
    match source:
        case OpenAICapabilityEvidenceSource.EXPLICIT:
            return 4
        case OpenAICapabilityEvidenceSource.PROVIDER_CAPABILITY:
            return 3
        case (
            OpenAICapabilityEvidenceSource.MODALITY
            | OpenAICapabilityEvidenceSource.SUPPORTED_PARAMETERS
        ):
            return 2
        case OpenAICapabilityEvidenceSource.FALLBACK:
            return 1
        case _:
            return 0


def _record(
    evidence: dict[str, dict[str, _Evidence]],
    category: str,
    token: str,
    supported: bool,
    source: OpenAICapabilityEvidenceSource,
) -> None:
    category_evidence = evidence.get(category)
    if category_evidence is None or token not in category_evidence:
        return
    current = category_evidence[token]
    if _source_strength(source) <= _source_strength(current.source):
        return
    category_evidence[token] = _Evidence(
        (
            OpenAICapabilityEvidenceStatus.SUPPORTED
            if supported
            else OpenAICapabilityEvidenceStatus.UNSUPPORTED
        ),
        source,
    )


def _reported_modalities(model_def: Mapping[str, JSONValue]) -> list[str] | None:
    value = model_def.get("modalities")
    architecture = model_def.get("architecture")
    if not isinstance(value, list) and isinstance(architecture, Mapping):
        value = architecture.get("input_modalities")
    if not isinstance(value, list):
        return None
    reported: list[str] = []
    for entry in value:
        if not isinstance(entry, str):
            continue
        normalized = entry.strip().lower()
        if normalized == _IMAGE_MODALITY_ALIAS:
            normalized = OpenAIModality.VISION.value
        if (
            normalized in openai_capability_tokens()[_MODALITIES_CATEGORY]
            and normalized not in reported
        ):
            reported.append(normalized)
    return reported or None


def _apply_modality_evidence(
    evidence: dict[str, dict[str, _Evidence]],
    reported_modalities: list[str] | None,
    *,
    input_only: bool,
) -> None:
    if reported_modalities is None:
        return
    source = OpenAICapabilityEvidenceSource.MODALITY
    for modality in openai_capability_tokens()[_MODALITIES_CATEGORY]:
        if input_only and modality not in reported_modalities:
            continue
        _record(
            evidence,
            _MODALITIES_CATEGORY,
            modality,
            modality in reported_modalities,
            source,
        )
    for modality, feature in OPENAI_MODALITY_CHAT_FEATURE_LINKS:
        _record(
            evidence,
            _CHAT_FEATURES_CATEGORY,
            feature,
            modality in reported_modalities,
            source,
        )


def _apply_explicit_evidence(
    evidence: dict[str, dict[str, _Evidence]],
    reported: JSONValue,
    source: OpenAICapabilityEvidenceSource = OpenAICapabilityEvidenceSource.EXPLICIT,
) -> None:
    if not isinstance(reported, Mapping):
        return
    for category, features in reported.items():
        if not isinstance(category, str) or not isinstance(features, Mapping):
            continue
        for token, supported in features.items():
            if isinstance(token, str) and isinstance(supported, bool):
                _record(
                    evidence,
                    category,
                    token,
                    supported,
                    source,
                )


def _apply_provider_evidence(
    evidence: dict[str, dict[str, _Evidence]],
    reported: JSONValue,
) -> None:
    if not isinstance(reported, Mapping):
        return
    for field_name, category, token in _PROVIDER_CAPABILITY_FIELDS:
        supported = reported.get(field_name)
        if isinstance(supported, bool):
            _record(
                evidence,
                category,
                token,
                supported,
                OpenAICapabilityEvidenceSource.PROVIDER_CAPABILITY,
            )


def _apply_parameter_evidence(
    evidence: dict[str, dict[str, _Evidence]],
    reported: JSONValue,
) -> None:
    if not isinstance(reported, list) or any(
        not isinstance(entry, str) or not entry.strip() for entry in reported
    ):
        return
    names = {
        entry.strip().lower() for entry in reported if isinstance(entry, str) and entry.strip()
    }
    for token, parameter_names in _PARAMETER_EVIDENCE:
        _record(
            evidence,
            _CHAT_FEATURES_CATEGORY,
            token,
            any(name in names for name in parameter_names),
            OpenAICapabilityEvidenceSource.SUPPORTED_PARAMETERS,
        )


def _apply_capability_modality_links(evidence: dict[str, dict[str, _Evidence]]) -> None:
    links = [
        ("chat_features", modality, feature)
        for modality, feature in OPENAI_MODALITY_CHAT_FEATURE_LINKS
    ]
    links.extend(OPENAI_MODALITY_MEDIA_CAPABILITY_LINKS)
    for category, modality, feature in links:
        feature_evidence = evidence[category][feature]
        if feature_evidence.status is OpenAICapabilityEvidenceStatus.SUPPORTED:
            _record(evidence, _MODALITIES_CATEGORY, modality, True, feature_evidence.source)


def _is_enabled(
    category: str,
    token: str,
    entry: _Evidence,
    unknown_capability_defaults: Mapping[str, JSONValue] | None,
) -> bool:
    if entry.status is OpenAICapabilityEvidenceStatus.UNKNOWN:
        defaults = (
            unknown_capability_defaults.get(category) if unknown_capability_defaults else None
        )
        value = defaults.get(token) if isinstance(defaults, Mapping) else None
        if isinstance(value, bool):
            return value
        return (category, token) in _COMPATIBILITY_DEFAULTS or (
            category == _MODALITIES_CATEGORY and token == OpenAIModality.TEXT.value
        )
    return entry.status is OpenAICapabilityEvidenceStatus.SUPPORTED


def build_openai_model_unknown_defaults(upstream_model_name: str) -> JSONDict:
    defaults: JSONDict = {
        category: {token: (category, token) in _COMPATIBILITY_DEFAULTS for token in tokens}
        for category, tokens in openai_capability_tokens().items()
    }
    defaults["modalities"] = {OpenAIModality.TEXT.value: True}
    defaults["endpoints"] = {
        OpenAIEndpoint.CHAT_COMPLETIONS.value: True,
        OpenAIEndpoint.COMPLETIONS.value: True,
        OpenAIEndpoint.RESPONSES.value: True,
        OpenAIEndpoint.EMBEDDINGS.value: "embed" in upstream_model_name.casefold(),
    }
    defaults["responses_features"] = {"create": True}
    return defaults


def build_openai_model_capability_profile(
    model_def: Mapping[str, JSONValue],
    *,
    fallback_capabilities: JSONValue = None,
    unknown_capability_defaults: Mapping[str, JSONValue] | None = None,
) -> JSONDict:
    unknown = OpenAICapabilityEvidenceStatus.UNKNOWN
    default = OpenAICapabilityEvidenceSource.DEFAULT
    evidence = {
        category: {token: _Evidence(unknown, default) for token in tokens}
        for category, tokens in openai_capability_tokens().items()
    }
    _apply_explicit_evidence(evidence, model_def.get("openai_capabilities"))
    _apply_provider_evidence(evidence, model_def.get("capabilities"))
    _apply_modality_evidence(
        evidence,
        _reported_modalities(model_def),
        input_only=not isinstance(model_def.get("modalities"), list),
    )
    _apply_parameter_evidence(evidence, model_def.get("supported_parameters"))
    _apply_capability_modality_links(evidence)
    _apply_explicit_evidence(
        evidence, fallback_capabilities, OpenAICapabilityEvidenceSource.FALLBACK
    )
    _apply_capability_modality_links(evidence)
    modalities = [
        token
        for token, entry in evidence[_MODALITIES_CATEGORY].items()
        if _is_enabled(_MODALITIES_CATEGORY, token, entry, unknown_capability_defaults)
    ] or [OpenAIModality.TEXT.value]
    capabilities: JSONDict = {"modalities": list(modalities)}
    evidence_payload: JSONDict = {}
    for category, entries in evidence.items():
        evidence_payload[category] = {
            token: {"status": entry.status.value, "source": entry.source.value}
            for token, entry in entries.items()
        }
        if category == _MODALITIES_CATEGORY:
            continue
        section: JSONDict = {
            token: _is_enabled(category, token, entry, unknown_capability_defaults)
            for token, entry in entries.items()
        }
        capabilities[category] = section
        capabilities.update(section)
    return {
        "modalities": modalities,
        "openai_capabilities": capabilities,
        OPENAI_CAPABILITY_EVIDENCE_KEY: evidence_payload,
    }
