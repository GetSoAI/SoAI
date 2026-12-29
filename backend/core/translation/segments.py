"""SoAI - Frozen translation segment records [backend/core/translation/segments.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from core.translation.contracts import TranslationSpan
from core.types.json import JSONDict

__all__ = (
    "TranslationBatchResult",
    "TranslationProtection",
    "TranslationSegment",
    "TranslationSourcePlan",
    "TranslationSourceProtection",
    "TranslationSourceUnit",
    "ValidatedTranslationSegment",
)


@dataclass(frozen=True, slots=True)
class TranslationSourceProtection:
    span: TranslationSpan
    type: Literal["fixed", "number"]


@dataclass(frozen=True, slots=True)
class TranslationSourceUnit:
    item_id: str
    span: TranslationSpan
    protected_spans: tuple[TranslationSourceProtection, ...]


@dataclass(frozen=True, slots=True)
class TranslationProtection:
    token: str
    source: str
    type: Literal["fixed", "number"] = "fixed"


@dataclass(frozen=True, slots=True)
class TranslationSegment:
    id: str
    item_id: str
    span: TranslationSpan
    text: str
    protection: tuple[TranslationProtection, ...]

    def to_dict(self) -> JSONDict:
        return {
            "id": self.id,
            "item_id": self.item_id,
            "start": self.span.start,
            "end": self.span.end,
            "text": self.text,
            "protection": [
                {"token": entry.token, "source": entry.source, "type": entry.type}
                for entry in self.protection
            ],
        }


@dataclass(frozen=True, slots=True)
class ValidatedTranslationSegment:
    id: str
    text: str


@dataclass(frozen=True, slots=True)
class TranslationBatchResult:
    translated: tuple[ValidatedTranslationSegment, ...]
    failed_ids: tuple[str, ...]
    failure_message: str | None = None


@dataclass(frozen=True, slots=True)
class TranslationSourcePlan:
    token_prefix: str
    units: tuple[TranslationSourceUnit, ...]
