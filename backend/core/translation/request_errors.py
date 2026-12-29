"""SoAI - Safe translation request validation causes [backend/core/translation/request_errors.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import Literal

from core.errors.exceptions import SecurityError, SoAIError, ValidationError
from core.errors.payload import ErrorPublicPayload
from core.errors.public_projection import apply_public_error_payload

__all__ = ("build_translation_request_error",)


def build_translation_request_error(
    error: SoAIError,
    *,
    reason: Literal["context_limit", "payload_limit", "output_limit"] | None = None,
) -> SoAIError:
    apply_public_error_payload(
        error,
        ErrorPublicPayload(
            code=(
                str(error.code)
                if isinstance(error, SecurityError)
                else (
                    "translation_invalid_request"
                    if isinstance(error, ValidationError)
                    else "translation_failed"
                )
            ),
            message=str(error),
            details={"reason": reason} if reason is not None else None,
            http_status=error.http_status,
        ),
    )
    return error
