"""SoAI - OpenAI capability evidence payload validation [backend/core/openai/capability_evidence_contract.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Mapping
from enum import Enum
from functools import cache
from typing import TYPE_CHECKING

from core.openai.capability_taxonomy import OPENAI_FEATURE_MATRIX, OpenAIModality

if TYPE_CHECKING:
    from core.types.json import JSONDict, JSONValue

__all__ = (
    "OpenAICapabilityEvidenceStatus",
    "OpenAICapabilityEvidenceSource",
    "normalize_openai_capability_evidence",
    "openai_capability_tokens",
    "extract_openai_model_capability_facts",
)


class OpenAICapabilityEvidenceStatus(str, Enum):
    SUPPORTED = "supported"
    UNSUPPORTED = "unsupported"
    UNKNOWN = "unknown"


class OpenAICapabilityEvidenceSource(str, Enum):
    FALLBACK = "fallback"
    EXPLICIT = "explicit"
    PROVIDER_CAPABILITY = "provider_capability"
    MODALITY = "modality"
    SUPPORTED_PARAMETERS = "supported_parameters"
    DEFAULT = "default"


@cache
def openai_capability_tokens() -> Mapping[str, tuple[str, ...]]:
    tokens = {
        category: tuple(token for token, _flag in entries)
        for category, entries in OPENAI_FEATURE_MATRIX
    }
    tokens["modalities"] = tuple(modality.value for modality in OpenAIModality)
    return tokens


def _normalize_evidence_entry(entry: Mapping[str, JSONValue]) -> JSONDict | None:
    status = entry.get("status")
    source = entry.get("source")
    if not isinstance(status, str) or not isinstance(source, str):
        return None
    try:
        return {
            "status": OpenAICapabilityEvidenceStatus(status).value,
            "source": OpenAICapabilityEvidenceSource(source).value,
        }
    except ValueError:
        return None


def normalize_openai_capability_evidence(value: JSONValue) -> JSONDict | None:
    if not isinstance(value, Mapping):
        return None
    normalized: JSONDict = {}
    for category, tokens in openai_capability_tokens().items():
        entries = value.get(category)
        if not isinstance(entries, Mapping):
            continue
        category_payload: JSONDict = {}
        for token in tokens:
            entry = entries.get(token)
            normalized_entry = (
                _normalize_evidence_entry(entry) if isinstance(entry, Mapping) else None
            )
            if normalized_entry is not None:
                category_payload[token] = normalized_entry
        if category_payload:
            normalized[category] = category_payload
    return normalized or None


def extract_openai_model_capability_facts(model: Mapping[str, JSONValue]) -> JSONDict:
    evidence = normalize_openai_capability_evidence(model.get("openai_capability_evidence"))
    facts: JSONDict = {}
    if evidence is None:
        return facts
    for category, tokens in openai_capability_tokens().items():
        entries = evidence.get(category)
        if not isinstance(entries, Mapping):
            continue
        category_facts: JSONDict = {}
        for token in tokens:
            entry = entries.get(token)
            status = entry.get("status") if isinstance(entry, Mapping) else None
            if status in ("supported", "unsupported"):
                category_facts[token] = status == "supported"
        if category_facts:
            facts[category] = category_facts
    return facts
