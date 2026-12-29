"""SoAI - Safe external provider public projection [backend/core/models/external_provider_public_projection.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.errors.public_projection import project_public_error_code
from core.models.external_provider_record import (
    ExternalProviderRecord,
    coerce_external_provider_internal_record,
)
from core.security.response_redaction import (
    REDACTED_PLACEHOLDER,
    redact_response_payload,
)
from core.serialization.json import normalize_for_json
from core.types.json_value import coerce_json_dict, coerce_str_dict

if TYPE_CHECKING:
    from core.types.json import JSONDict

__all__ = (
    "coerce_external_provider_record",
    "project_external_provider_status_error",
    "sanitize_provider_audit",
)


def project_external_provider_status_error(status: str | None) -> JSONDict | None:
    match status:
        case "AUTH_REQUIRED":
            code = "inference_authentication_failed"
            message = "Provider authentication failed."
        case "TIMEOUT":
            code = "provider_unreachable"
            message = "Provider validation timed out."
        case "ERROR":
            code = "provider_unavailable"
            message = "Provider validation failed."
        case _:
            return None
    return project_public_error_code(code=code, message=message).to_dict()


def coerce_external_provider_record(
    value: JSONDict,
    *,
    label: str,
) -> ExternalProviderRecord:
    internal = coerce_external_provider_internal_record(value, label=label)
    internal.pop("configuration_fingerprint", None)
    record: ExternalProviderRecord = internal
    if error_payload := project_external_provider_status_error(record.get("last_status")):
        record["last_error_payload"] = error_payload
    if "api_key" in record:
        record["api_key"] = REDACTED_PLACEHOLDER
    if "extra_headers" in record:
        redacted_headers_value = redact_response_payload(record["extra_headers"])
        redacted_headers = coerce_str_dict(redacted_headers_value)
        if redacted_headers is not None:
            record["extra_headers"] = redacted_headers
    if "extra_query_params" in record:
        redacted_query_value = redact_response_payload(record["extra_query_params"])
        redacted_query = coerce_str_dict(redacted_query_value)
        if redacted_query is not None:
            record["extra_query_params"] = redacted_query
    return record


def sanitize_provider_audit[T](details: T, _details_type: type[T] | None = None) -> JSONDict:
    _ = _details_type
    normalized = normalize_for_json(details)
    redacted = redact_response_payload(normalized)
    sanitized = coerce_json_dict(redacted)
    if sanitized is None:
        return {}
    sanitized.pop("api_key", None)
    sanitized.pop("configuration_fingerprint", None)
    return sanitized
