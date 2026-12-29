"""SoAI - Provider catalog validators tied to inspected model scopes [backend/core/models/provider_catalog_observation.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Mapping

from core.models.capability_inspection import read_cached_model_capability_inspection
from core.models.provider_backing import get_model_provider_id
from core.types.json import JSONDict, JSONValue

__all__ = ("provider_catalog_conditional_headers", "read_provider_catalog_validators")


def _valid_validator(value: JSONValue) -> str | None:
    if not isinstance(value, str) or not value or len(value) > 4096:
        return None
    if any(
        ord(character) < 32 or ord(character) > 255 or ord(character) == 127 for character in value
    ):
        return None
    return value


def read_provider_catalog_validators(headers: Mapping[str, str]) -> JSONDict:
    normalized = {name.casefold(): value for name, value in headers.items()}
    validators: JSONDict = {}
    for header, field in (("etag", "etag"), ("last-modified", "last_modified")):
        value = _valid_validator(normalized.get(header))
        if value is not None:
            validators[field] = value
    return validators


def provider_catalog_conditional_headers(
    models: Mapping[str, JSONDict],
    configuration_fingerprint: str,
    *,
    provider_id: str | None = None,
) -> dict[str, str]:
    if not models:
        return {}
    common: JSONDict | None = None
    for model in models.values():
        if provider_id is not None and get_model_provider_id(model) != provider_id:
            continue
        inspection = model.get("capability_inspection")
        if not isinstance(inspection, Mapping):
            return {}
        fingerprint = inspection.get("input_fingerprint")
        cached = (
            read_cached_model_capability_inspection(model, fingerprint)
            if isinstance(fingerprint, str)
            else None
        )
        if (
            inspection.get("outcome") != "success"
            or inspection.get("provider_configuration_fingerprint") != configuration_fingerprint
            or not isinstance(fingerprint, str)
            or cached is None
            or cached["openai_capabilities"] != model.get("openai_capabilities")
        ):
            return {}
        validators = inspection.get("provider_catalog_validators")
        if not isinstance(validators, dict) or (common is not None and common != validators):
            return {}
        common = validators
    headers: dict[str, str] = {}
    for field, header in (("etag", "If-None-Match"), ("last_modified", "If-Modified-Since")):
        value = _valid_validator(common.get(field) if common is not None else None)
        if value is not None:
            headers[header] = value
    return headers
