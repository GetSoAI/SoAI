"""SoAI - Stable hardware device identifiers [backend/core/hardware/device_identity.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.errors.exceptions import ValidationError

__all__ = ("create_device_id",)


def create_device_id(prefix: str, primary: str | float | None) -> str:
    if primary is None:
        raise ValidationError(f"{prefix} device identifier is missing.")
    token = str(primary).strip()
    if not token:
        raise ValidationError(f"{prefix} device identifier is empty.")
    return f"{prefix}:{token.lower()}"
