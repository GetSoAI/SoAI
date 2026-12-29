"""SoAI - People catalog and message windows [backend/core/people_chat/queries.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from core.errors.exceptions import ValidationError

PEOPLE_PAGE_SIZE = 40


@dataclass(frozen=True, slots=True)
class MemberRemoval:
    draft_revision: int
    staged_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class MemberSettings:
    archived: bool
    title: str | None
    color: str | None
    favorite: bool

    def __post_init__(self) -> None:
        if self.title is not None and (
            not self.title.strip() or len(self.title) > 250 or "\x00" in self.title
        ):
            raise ValidationError("Invalid conversation title.")


@dataclass(frozen=True, slots=True)
class CatalogCursor:
    viewer_id: int
    boot_id: str
    archived: bool
    directory_revision: int
    revision: int
    before: int


@dataclass(frozen=True, slots=True)
class MessageWindow:
    mode: Literal["tail", "before", "after", "around", "changes", "receipt"]
    anchor: int = 0
    upper: int | None = None
    request_id: str | None = None

    def __post_init__(self) -> None:
        if self.anchor < 0 or (self.mode in ("before", "around") and not self.anchor):
            raise ValidationError("Invalid message anchor.")
        if self.mode in ("tail", "receipt") and self.anchor:
            raise ValidationError("Unexpected message anchor.")
        if (self.mode == "changes") != (self.upper is not None) or (
            self.upper is not None and self.upper < self.anchor
        ):
            raise ValidationError("Invalid change interval.")
        if (self.mode == "receipt") != (self.request_id is not None):
            raise ValidationError("Invalid receipt selector.")


__all__ = ("PEOPLE_PAGE_SIZE", "MemberSettings", "MemberRemoval", "CatalogCursor", "MessageWindow")
