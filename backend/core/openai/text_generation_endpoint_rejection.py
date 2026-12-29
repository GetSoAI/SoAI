"""SoAI - Responses endpoint rejection classification [backend/core/openai/text_generation_endpoint_rejection.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

import httpx2

from core.errors.exceptions import SoAIError
from core.openai.openai_sse_error_escalation import OpenAIStreamError
from core.openai.provider_error_explanations import (
    UpstreamFailureType,
    resolve_upstream_failure_type,
)
from core.openai.provider_failure_classification import ENDPOINT_REJECTION_CODES
from core.openai.provider_http_errors import build_openai_provider_http_error

if TYPE_CHECKING:
    from core.types.json import JSONValue

__all__ = ("should_retry_chat_after_responses_rejection",)


def should_retry_chat_after_responses_rejection(
    exception: Exception, *, responses_confirmed: bool
) -> bool:
    if isinstance(exception, httpx2.HTTPStatusError):
        response = exception.response
        if response.status_code not in (400, 404, 405, 422, 501):
            return False
        try:
            body_text = response.text
        except httpx2.ResponseNotRead:
            return False
        exception = build_openai_provider_http_error(
            None,
            status=response.status_code,
            body_text=body_text,
            headers=None,
            request_payload=None,
            trace_id=None,
        )
    if not isinstance(exception, SoAIError):
        return False
    details = exception.details or {}
    failure = resolve_upstream_failure_type(details)
    if failure not in (
        None,
        UpstreamFailureType.INVALID_REQUEST,
        UpstreamFailureType.MODEL_UNAVAILABLE,
    ):
        return False
    status = details.get("upstream_http_status")
    code = details.get("upstream_error_code")
    explicit_rejection = isinstance(code, str) and code in ENDPOINT_REJECTION_CODES
    if status is None and isinstance(exception, OpenAIStreamError):
        return exception.origin == "upstream" and explicit_rejection
    if status not in (0, 400, 404, 405, 422, 501):
        return False
    if explicit_rejection:
        return True
    explanation = details.get("upstream_explanation")
    message = explanation.casefold() if isinstance(explanation, str) else None
    if not responses_confirmed and _is_missing_route(
        status=status,
        code=code,
        error_type=details.get("upstream_error_type"),
        error_param=details.get("upstream_error_param"),
        message=message,
    ):
        return True
    if message is None:
        return False
    endpoint_named = "responses" in message or "/chat/completions" in message
    definitive = any(
        phrase in message
        for phrase in (
            "not supported",
            "does not support",
            "unsupported endpoint",
            "unknown endpoint",
            "unexpected endpoint",
            "invalid url (post ",
            "not implemented",
            "cannot be used",
        )
    )
    return endpoint_named and definitive


def _is_missing_route(
    *,
    status: JSONValue,
    code: JSONValue,
    error_type: JSONValue,
    error_param: JSONValue,
    message: str | None,
) -> bool:
    if status == 405:
        return True
    if status != 404 or error_param is not None:
        return False
    if code == "404" and error_type == "not_found_error":
        return message == "file not found"
    if code is not None or error_type is not None:
        return False
    return message in (None, "not found", "404 page not found")
