"""SoAI - Stable release upgrade limits for bootstrap and runtime [backend/core/meta/software_upgrade_window.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.errors.exceptions import ValidationError

__all__ = ("OLDEST_SOFTWARE_UPGRADE_SOURCE", "minimum_source_release")

OLDEST_SOFTWARE_UPGRADE_SOURCE = "1.1.0"


def minimum_source_release(major: int, minor: int, patch: int) -> str:
    if (major, minor, patch) < (1, 1, 0):
        raise ValidationError("Software upgrade targets must be SoAI 1.1.0 or newer.")
    source_major = major - 1 if major > 1 and minor == 0 and patch == 0 else major
    return OLDEST_SOFTWARE_UPGRADE_SOURCE if source_major == 1 else f"{source_major}.0.0"
