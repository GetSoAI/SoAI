"""SoAI - Persisted discovery admission receipts [backend/core/models/discovery_result.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.errors.exceptions import ValidationError
from core.types.json import JSONDict

__all__ = ("discovery_admitted_ids", "merge_discovery_result")


def discovery_admitted_ids(result: JSONDict) -> set[str]:
    identifiers = result.get("added_universal_ids", [])
    if not isinstance(identifiers, list) or any(
        not isinstance(identifier, str) or not identifier for identifier in identifiers
    ):
        raise ValidationError("Model discovery admission receipt is invalid.")
    return {identifier for identifier in identifiers if isinstance(identifier, str)}


def merge_discovery_result(result: JSONDict, admitted: set[str]) -> JSONDict:
    identifiers = sorted(discovery_admitted_ids(result) | admitted)
    return {**result, "added_universal_ids": identifiers, "new_model_count": len(identifiers)}
