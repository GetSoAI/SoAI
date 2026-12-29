"""SoAI - Translation recovery causes [backend/core/translation/recovery.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

__all__ = (
    "TRANSLATION_CLOCK_ROLLBACK_MESSAGE",
    "TRANSLATION_INTERRUPTED_MESSAGE",
    "TRANSLATION_RECORD_REJECTION_MESSAGE",
    "TRANSLATION_RESTORE_MESSAGE",
)


TRANSLATION_RECORD_REJECTION_MESSAGE = (
    "This translation cannot resume because its saved execution record is invalid or unsupported. "
    "Update the application and review the task diagnostics before submitting again."
)
TRANSLATION_INTERRUPTED_MESSAGE = (
    "The translation was interrupted after possible model execution. "
    "Review completed segments before submitting a new request."
)
TRANSLATION_CLOCK_ROLLBACK_MESSAGE = (
    "The system clock moved behind the translation checkpoint. "
    "Correct the clock before submitting again."
)
TRANSLATION_RESTORE_MESSAGE = (
    "This translation was interrupted by database restore. "
    "Review completed segments before submitting a new request."
)
