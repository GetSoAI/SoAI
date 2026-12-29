"""SoAI - Normalized image codec rejection classification [backend/core/openai/image_format_rejection.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import re
from enum import Enum

import httpx2

from core.errors.exceptions import SoAIError
from core.openai.provider_error_explanations import (
    UpstreamFailureType,
    resolve_upstream_failure_type,
)
from core.openai.provider_http_errors import build_openai_provider_http_error
from core.openai.text_generation_endpoint import PROVIDER_GENERATION_ACCEPTED_DETAIL
from core.validation.integers import is_strict_int

__all__ = ("ImageFormatRejection", "resolve_image_format_rejection")


class ImageFormatRejection(Enum):
    UNSUPPORTED_FORMAT = "unsupported_format"
    DECODER_REJECTION = "decoder_rejection"


_FORMAT_CODES = frozenset(
    (
        "unsupported_image_format",
        "invalid_image_format",
        "unsupported_media_type",
        "image_format_not_supported",
    )
)
_DECODER_CODES = frozenset(("image_decode_error", "image_decoder_error", "image_decoding_error"))
_FORMAT_REJECTION = (
    r"\b(?:unsupported|unrecognized|unknown)\s+(?:image\s+)?(?:format|file\s*type|mime\s*type|encoding)\b"
    r"|\b(?:webp|png|jpeg|jpg|image\s+format|image\s+type)\b[^.\n]{0,80}\b(?:not\s+supported|unsupported|not\s+accepted)\b"
    r"|\b(?:unsupported|not\s+supported|cannot\s+decode)\b[^.\n]{0,40}\b(?:webp|png|jpeg|jpg)\b"
)
_DECODER_REJECTION = r"\b(?:failed|unable)\s+to\s+decode\s+(?:the\s+)?(?:input\s+)?image\b|\bcannot\s+decode\s+(?:the\s+)?image\b|\bimage\s+decoder\s+failed\b"


def resolve_image_format_rejection(exception: Exception) -> ImageFormatRejection | None:
    if isinstance(exception, httpx2.HTTPStatusError):
        try:
            explanation = exception.response.text
        except httpx2.ResponseNotRead:
            return None
        exception = build_openai_provider_http_error(
            None,
            status=exception.response.status_code,
            body_text=explanation,
            headers=None,
            request_payload=None,
            trace_id=None,
        )
    if not isinstance(exception, SoAIError):
        return None
    details = exception.details or {}
    if details.get(PROVIDER_GENERATION_ACCEPTED_DETAIL) is True:
        return None
    failure = resolve_upstream_failure_type(details)
    if failure not in (
        UpstreamFailureType.INVALID_MEDIA,
        UpstreamFailureType.INVALID_REQUEST,
        UpstreamFailureType.UNSUPPORTED_VISION_REQUEST,
    ):
        return None
    status = details.get("upstream_http_status")
    if not is_strict_int(status) or status not in (0, 400, 415, 422, 500):
        return None
    code = details.get("upstream_error_code")
    code = code if isinstance(code, str) else ""
    if status == 500 and code not in _FORMAT_CODES and code not in _DECODER_CODES:
        return None
    message = details.get("upstream_explanation")
    message = message.casefold()[:4096] if isinstance(message, str) else ""
    reason = details.get("upstream_media_reason")
    if reason in ("size", "retrieval") or "base64" in message or "context" in message:
        return None
    if re.search(r"\b(?:too\s+(?:large|big)|dimensions?|resolution|pixels?)\b", message):
        return None
    if code in _FORMAT_CODES or (reason == "format" and re.search(_FORMAT_REJECTION, message)):
        return ImageFormatRejection.UNSUPPORTED_FORMAT
    if code in _DECODER_CODES or (reason == "decoding" and re.search(_DECODER_REJECTION, message)):
        return ImageFormatRejection.DECODER_REJECTION
    return None
