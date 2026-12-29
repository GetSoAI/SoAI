"""SoAI - Sensitive data redaction utilities for logging [backend/core/logging/redaction.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from traceback import TracebackException
from typing import TYPE_CHECKING

from core.security.public_text_redaction import redact_diagnostic_text_fragments
from core.security.sensitive_detection import is_sensitive_key_name

if TYPE_CHECKING:
    from types import TracebackType

    from core.types.json import JSONValue

__all__ = (
    "format_redacted_exception",
    "is_sensitive_key",
    "redact_value",
)

MAX_DISPLAY_LENGTH = 100
REVEAL_CHARS = 4


def format_redacted_exception(
    exception: BaseException, exception_traceback: TracebackType | None
) -> str:
    diagnostic = TracebackException(type(exception), exception, exception_traceback)
    pending = [diagnostic]
    while pending:
        current = pending.pop()
        if current.__notes__ is not None:
            current.__notes__ = [
                redact_diagnostic_text_fragments(note) for note in current.__notes__
            ]
        if current.__cause__ is not None:
            pending.append(current.__cause__)
        if current.__context__ is not None:
            pending.append(current.__context__)
        if current.exceptions is not None:
            pending.extend(current.exceptions)
    return "\n".join(
        redact_diagnostic_text_fragments(fragment.removesuffix("\n"))
        for fragment in diagnostic.format()
    ).rstrip("\n")


def is_sensitive_key(key: str) -> bool:
    return is_sensitive_key_name(key)


def redact_value(key: str, value: JSONValue, *, max_length: int = MAX_DISPLAY_LENGTH) -> str:
    if value is None:
        return "None"
    string_value = str(value)
    if is_sensitive_key(key):
        value_length = len(string_value)
        if value_length <= REVEAL_CHARS * 2:
            return "*" * value_length
        prefix = string_value[:REVEAL_CHARS]
        suffix = string_value[-REVEAL_CHARS:]
        return f"{prefix}****...****{suffix}"
    if len(string_value) > max_length:
        return f"{string_value[:max_length]}... [truncated]"
    return string_value
