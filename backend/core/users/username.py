"""SoAI - Canonical WebUI username contract [backend/core/users/username.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import re

from core.errors.exceptions import ValidationError

USERNAME_MIN_LENGTH = 3
USERNAME_MAX_LENGTH = 50
USERNAME_PATTERN_TEXT = r"[A-Za-z0-9_.-]*"


def is_username_prefix(value: str) -> bool:
    return (
        len(value) <= USERNAME_MAX_LENGTH
        and re.fullmatch(USERNAME_PATTERN_TEXT, value, re.ASCII) is not None
    )


def require_canonical_username(value: str) -> str:
    if not isinstance(value, str):
        raise ValidationError("Username must be a string.")
    if len(value) < USERNAME_MIN_LENGTH or not is_username_prefix(value):
        raise ValidationError(
            "Username must be 3-50 ASCII letters, numbers, dots, underscores, or hyphens."
        )
    return value.lower()


__all__ = (
    "is_username_prefix",
    "USERNAME_MAX_LENGTH",
    "USERNAME_MIN_LENGTH",
    "USERNAME_PATTERN_TEXT",
    "require_canonical_username",
)
