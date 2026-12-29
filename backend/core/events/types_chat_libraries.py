"""SoAI - Owner-scoped chat and Studio library invalidations [backend/core/events/types_chat_libraries.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass

from core.events.types_base import Event

__all__ = (
    "ChatPresetLibraryChangedEvent",
    "PeopleChatChangedEvent",
    "PeopleDirectoryChangedEvent",
    "MemoryLibraryChangedEvent",
    "StudioPresetLibraryChangedEvent",
)


@dataclass(slots=True)
class PeopleChatChangedEvent(Event):
    user_id: int


@dataclass(slots=True)
class PeopleDirectoryChangedEvent(Event): ...


@dataclass(slots=True)
class MemoryLibraryChangedEvent(Event):
    user_id: int


@dataclass(slots=True)
class ChatPresetLibraryChangedEvent(Event):
    user_id: int


@dataclass(slots=True)
class StudioPresetLibraryChangedEvent(Event):
    user_id: int
