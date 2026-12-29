"""SoAI - Canonical Studio history search folding [backend/core/studio/history_search.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from unicodedata import normalize

from core.types.json import JSONDict, JSONValue

__all__ = ("STUDIO_IMAGE_SCOPE", "build_studio_history_fields", "fold_studio_search")

STUDIO_IMAGE_SCOPE = "image"


def build_studio_history_fields(
    *,
    scope: str,
    operation: str,
    model: str,
    prompt: str | None,
    translation: str | None,
    requested_outputs: int,
) -> JSONDict:
    return {
        "scope": scope,
        "operation": operation,
        "model": model,
        "prompt": prompt,
        "translation": translation,
        "requested_outputs": requested_outputs,
    }


def fold_studio_search(value: JSONValue | bytes) -> str:
    return normalize("NFKC", value).casefold() if isinstance(value, str) else ""
