"""SoAI - File content precondition failures [backend/core/files/content_errors.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.errors.exceptions import PreconditionError, ValidationError

__all__ = (
    "FileContentChangedError",
    "FileContentLimitExceededError",
    "LinkedFileMissingError",
    "build_conversion_consent_error",
    "build_conversion_validation_error",
)


def build_conversion_validation_error(message: str, *, field: str | None = None) -> ValidationError:
    failure = ValidationError(message)
    failure.public_message = message
    failure.public_param = field
    return failure


def build_conversion_consent_error(loss: str) -> ValidationError:
    return build_conversion_validation_error(
        f"{loss} To accept this, set allow_metadata_loss to true in options.",
        field="allow_metadata_loss",
    )


class FileContentChangedError(PreconditionError):
    code: str | int = "file_content_changed"
    public_message: str | None = "The file changed during the operation. Select it again and retry."


class FileContentLimitExceededError(ValidationError): ...


class LinkedFileMissingError(ValidationError):
    code: str | int = "linked_file_missing"
