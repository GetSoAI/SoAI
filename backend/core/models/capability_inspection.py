"""SoAI - Persistent model capability inspection records [backend/core/models/capability_inspection.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from typing import Literal

from core.models.provider_backing import is_provider_backed_model
from core.openai.capability_evidence import (
    OPENAI_CAPABILITY_EVIDENCE_KEY,
    build_openai_model_capability_profile,
    build_openai_model_unknown_defaults,
)
from core.openai.capability_evidence_contract import (
    extract_openai_model_capability_facts,
    normalize_openai_capability_evidence,
    openai_capability_tokens,
)
from core.serialization.json import normalize_for_json, serialize_json_compact_stable_strict
from core.serialization.json_parsing import parse_json_value_or_none
from core.timing.epoch import epoch_ms
from core.types.json import JSONDict, JSONValue
from core.types.json_value import copy_json_dict

__all__ = (
    "build_model_capability_inspection",
    "model_capability_inspection_fingerprint",
    "read_cached_model_capability_inspection",
    "project_model_capability_inspection",
    "plugin_capability_inspection_identity",
    "model_requires_capability_backfill",
    "degrade_provider_model_capability_inspections",
)

_PROFILE_FIELDS = ("modalities", "openai_capabilities", OPENAI_CAPABILITY_EVIDENCE_KEY)


def model_capability_inspection_fingerprint(inputs: Mapping[str, JSONValue]) -> str:
    return hashlib.sha256(
        serialize_json_compact_stable_strict(normalize_for_json(inputs)).encode("utf-8")
    ).hexdigest()


def read_cached_model_capability_inspection(
    model: JSONDict | None, input_fingerprint: str, *, include_pending: bool = False
) -> JSONDict | None:
    if model is None:
        return None
    inspection = model.get("capability_inspection")
    allowed_outcomes = (
        ("success", "degraded", "pending") if include_pending else ("success", "degraded")
    )
    if (
        not isinstance(inspection, Mapping)
        or inspection.get("input_fingerprint") != input_fingerprint
        or inspection.get("outcome") not in allowed_outcomes
    ):
        return None
    observed = inspection.get("observed_at_ms")
    attempted = inspection.get("attempted_at_ms")
    observed_valid = isinstance(observed, int) and not isinstance(observed, bool) and observed > 0
    attempted_valid = (
        isinstance(attempted, int) and not isinstance(attempted, bool) and attempted > 0
    )
    if not observed_valid and not (
        inspection.get("outcome") in ("degraded", "pending")
        and observed is None
        and attempted_valid
    ):
        return None
    evidence = normalize_openai_capability_evidence(model.get(OPENAI_CAPABILITY_EVIDENCE_KEY))
    capabilities = model.get("openai_capabilities")
    modalities = model.get("modalities")
    if (
        evidence is None
        or not isinstance(capabilities, Mapping)
        or not isinstance(modalities, list)
        or not modalities
        or any(
            not isinstance(modality, str)
            or modality not in openai_capability_tokens()["modalities"]
            for modality in modalities
        )
    ):
        return None
    for category, tokens in openai_capability_tokens().items():
        entries = evidence.get(category)
        if not isinstance(entries, Mapping) or set(entries) != set(tokens):
            return None
        if category == "modalities":
            continue
        values = capabilities.get(category)
        if (
            not isinstance(values, Mapping)
            or any(not isinstance(values.get(token), bool) for token in tokens)
            or any(
                token in capabilities and capabilities[token] is not values[token]
                for token in tokens
            )
        ):
            return None
    for category, facts in extract_openai_model_capability_facts(model).items():
        if category == "modalities" or not isinstance(facts, Mapping):
            continue
        values = capabilities.get(category)
        if not isinstance(values, Mapping) or any(
            values.get(token) is not supported for token, supported in facts.items()
        ):
            return None
    cached = copy_json_dict(
        {name: model[name] for name in (*_PROFILE_FIELDS, "capability_inspection")}
    )
    upstream_name = inspection.get("upstream_model_name")
    defaults = build_openai_model_unknown_defaults(
        upstream_name if isinstance(upstream_name, str) else ""
    )
    cached_capabilities = cached["openai_capabilities"]
    if isinstance(cached_capabilities, dict):
        for category, entries in evidence.items():
            values = cached_capabilities.get(category)
            category_defaults = defaults.get(category)
            if not isinstance(entries, dict) or not isinstance(values, dict):
                continue
            if not isinstance(category_defaults, dict):
                continue
            for token, entry in entries.items():
                if isinstance(entry, dict) and entry.get("status") == "unknown":
                    enabled = category_defaults.get(token, False)
                    values[token] = enabled
                    cached_capabilities[token] = enabled
    return cached


def build_model_capability_inspection(
    metadata: Mapping[str, JSONValue],
    *,
    input_fingerprint: str,
    upstream_model_name: str,
    existing_model: JSONDict | None = None,
    failure_code: (
        Literal["metadata_unavailable", "metadata_invalid", "runtime_unavailable", "input_changed"]
        | None
    ) = None,
) -> JSONDict:
    cached = read_cached_model_capability_inspection(
        existing_model, input_fingerprint, include_pending=True
    )
    profile = (
        cached
        if failure_code is not None and failure_code != "input_changed" and cached is not None
        else build_openai_model_capability_profile(
            metadata,
            unknown_capability_defaults=build_openai_model_unknown_defaults(upstream_model_name),
        )
    )
    previous = cached.get("capability_inspection") if cached is not None else None
    previous_observed = previous.get("observed_at_ms") if isinstance(previous, Mapping) else None
    observed = int(epoch_ms())
    profile["capability_inspection"] = {
        "input_fingerprint": input_fingerprint,
        "upstream_model_name": upstream_model_name,
        "observed_at_ms": (
            previous_observed
            if failure_code is not None and previous_observed is not None
            else observed if failure_code is None else None
        ),
        "attempted_at_ms": observed,
        "outcome": "degraded" if failure_code is not None else "success",
        "failure_code": failure_code,
    }
    return copy_json_dict(profile)


def project_model_capability_inspection(value: JSONValue) -> JSONDict | None:
    if not isinstance(value, Mapping):
        return None
    outcome = value.get("outcome")
    if outcome not in ("success", "degraded", "pending"):
        return {"outcome": "degraded", "failure_code": "metadata_invalid"}
    projection: JSONDict = {"outcome": outcome}
    for name in ("observed_at_ms", "attempted_at_ms"):
        timestamp = value.get(name)
        if isinstance(timestamp, int) and not isinstance(timestamp, bool) and timestamp > 0:
            projection[name] = timestamp
    failure = value.get("failure_code")
    projection["failure_code"] = (
        failure
        if failure
        in ("metadata_unavailable", "metadata_invalid", "runtime_unavailable", "input_changed")
        else None
    )
    return projection


def plugin_capability_inspection_identity(plugin: JSONDict) -> str:
    backend = plugin.get("backend_status")
    if isinstance(backend, str):
        backend = parse_json_value_or_none(backend, field="plugin backend status")
    backend_version = backend.get("backend_version") if isinstance(backend, Mapping) else None
    return model_capability_inspection_fingerprint(
        {
            "file_hash": plugin.get("file_hash"),
            "backend_variant_id": plugin.get("backend_variant_id"),
            "backend_version": backend_version,
        }
    )


def model_requires_capability_backfill(
    model: JSONDict,
    plugin_identity: str,
    inspection_formats: frozenset[str] | None = None,
) -> bool:
    inspection = model.get("capability_inspection")
    if not isinstance(model.get("instruction_text_execution"), bool):
        return True
    if "local_image_execution" in model and not isinstance(inspection, Mapping):
        return True
    if not is_provider_backed_model(model):
        if inspection_formats is None:
            if not isinstance(inspection, Mapping):
                return False
        else:
            model_format = model.get("model_format")
            if not isinstance(model_format, str) or model_format not in inspection_formats:
                return False
    if not isinstance(inspection, Mapping) or inspection.get("plugin_identity") != plugin_identity:
        return True
    fingerprint = inspection.get("input_fingerprint")
    if not isinstance(fingerprint, str):
        return True
    cached = read_cached_model_capability_inspection(model, fingerprint)
    return cached is None or cached["openai_capabilities"] != model.get("openai_capabilities")


def degrade_provider_model_capability_inspections(
    models: Mapping[str, JSONDict], provider_configuration_fingerprint: str
) -> dict[str, JSONDict]:
    degraded: dict[str, JSONDict] = {}
    for model_id, model in models.items():
        inspection = model.get("capability_inspection")
        current_scope = (
            isinstance(inspection, Mapping)
            and inspection.get("provider_configuration_fingerprint")
            == provider_configuration_fingerprint
        )
        prior_fingerprint = (
            inspection.get("input_fingerprint") if isinstance(inspection, Mapping) else None
        )
        fingerprint = (
            prior_fingerprint
            if current_scope and isinstance(prior_fingerprint, str)
            else model_capability_inspection_fingerprint(
                {
                    "provider_configuration_fingerprint": provider_configuration_fingerprint,
                    "source_model_id": model.get("source_model_id"),
                }
            )
        )
        metadata = model.get("model_metadata")
        upstream_name = metadata.get("id") if isinstance(metadata, Mapping) else None
        if not isinstance(upstream_name, str) or not upstream_name:
            upstream_name = model.get("raw_upstream_model_id")
        profile = build_model_capability_inspection(
            {},
            input_fingerprint=fingerprint,
            upstream_model_name=upstream_name if isinstance(upstream_name, str) else "",
            existing_model=model,
            failure_code="metadata_unavailable",
        )
        details = profile["capability_inspection"]
        if isinstance(details, dict):
            details["provider_configuration_fingerprint"] = provider_configuration_fingerprint
        degraded[model_id] = {**model, **profile}
    return degraded
