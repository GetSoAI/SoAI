"""SoAI - Repository owner scoping normalization helpers [backend/database/repositories/owner_scope.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.errors.exceptions import ValidationError
from database.core.storage_fields import (
    normalize_optional_api_key_id,
    normalize_optional_user_id,
    read_stored_optional_api_key_id,
    read_stored_optional_user_id,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

    from database.core.sqlite_values import SQLiteValue

__all__ = (
    "OwnerScope",
    "is_anonymous_owner_id",
    "normalize_owner_scope",
    "read_stored_owner_scope",
)


_ANONYMOUS_OWNER_PREFIX = "__anon__:"


@dataclass(frozen=True, slots=True)
class OwnerScope:
    user_id: int | None
    api_key_id: str | None
    anonymous_owner_id: str | None = None


def normalize_owner_scope(*, user_id: int | None, api_key_id: str | None) -> OwnerScope:
    normalized_user_id = normalize_optional_user_id(user_id)
    owner_key = normalize_optional_api_key_id(api_key_id)
    if owner_key is None or not owner_key.startswith(_ANONYMOUS_OWNER_PREFIX):
        return OwnerScope(user_id=normalized_user_id, api_key_id=owner_key)
    if not is_anonymous_owner_id(owner_key):
        raise ValidationError("Anonymous ownership is invalid.")
    if normalized_user_id is not None:
        raise ValidationError("Anonymous ownership cannot include a user.")
    return OwnerScope(user_id=None, api_key_id=None, anonymous_owner_id=owner_key)


def is_anonymous_owner_id(value: str) -> bool:
    return value.startswith(_ANONYMOUS_OWNER_PREFIX) and len(value) > len(_ANONYMOUS_OWNER_PREFIX)


def _read_stored_value(
    row: Mapping[str, SQLiteValue],
    key: str,
    *,
    error_message: str,
) -> SQLiteValue:
    if key not in row:
        raise ValidationError(error_message)
    return row[key]


def read_stored_owner_scope(
    row: Mapping[str, SQLiteValue],
    *,
    user_id_key: str,
    token_id_key: str,
    error_message: str,
) -> OwnerScope:
    return OwnerScope(
        user_id=read_stored_optional_user_id(
            _read_stored_value(row, user_id_key, error_message=error_message),
            error_message=error_message,
        ),
        api_key_id=read_stored_optional_api_key_id(
            _read_stored_value(row, token_id_key, error_message=error_message),
            error_message=error_message,
        ),
    )
