"""SoAI - Signed release field validation [backend/app/updater/release_manifest_fields.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.errors.exceptions import ValidationError
from core.serialization.sha256_hexdigest import is_canonical_sha256_hexdigest
from core.types.json import JSONDict, JSONValue

__all__ = ("require_release_fields", "require_release_sha256")


def require_release_fields(payload: JSONDict, fields: frozenset[str], label: str) -> None:
    if frozenset(payload) != fields:
        raise ValidationError(f"{label} fields do not match the V1 contract.")


def require_release_sha256(value: JSONValue, field: str) -> str:
    if not isinstance(value, str) or not is_canonical_sha256_hexdigest(value):
        raise ValidationError(f"{field} must be a canonical SHA-256 digest.")
    return value
