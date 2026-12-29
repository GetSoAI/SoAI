"""SoAI - Fenced translation task write requests [backend/core/translation/lifecycle.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from core.translation.checkpoint import TranslationCheckpoint
    from core.types.json import JSONDict

__all__ = ("TranslationCheckpointWrite", "TranslationFinalizationClaim")


@dataclass(frozen=True, slots=True)
class TranslationFinalizationClaim:
    tracking_id: str | None
    checkpoint: TranslationCheckpoint | None


@dataclass(frozen=True, slots=True)
class TranslationCheckpointWrite:
    task_id: str
    tracking_id: str
    expected: TranslationCheckpoint
    checkpoint: TranslationCheckpoint
    continuation_state: JSONDict | None = None
    priority_order_at_ms: int | None = None
    prompt_tokens: int | None = None
