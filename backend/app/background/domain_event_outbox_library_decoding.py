"""SoAI - Chat library outbox event decoding [backend/app/background/domain_event_outbox_library_decoding.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Callable

from app.background.outbox_payload_parsing import coerce_outbox_int, coerce_outbox_str
from core.errors.exceptions import ValidationError
from core.events.types_base import Event
from core.events.types_chat_libraries import (
    ChatPresetLibraryChangedEvent,
    MemoryLibraryChangedEvent,
    PeopleChatChangedEvent,
    PeopleDirectoryChangedEvent,
    StudioPresetLibraryChangedEvent,
)
from core.events.types_skills import ConversationSkillsChangedEvent, SkillLibraryChangedEvent
from core.skills.selection import require_skill_revision
from core.types.json import JSONDict

__all__ = ("LIBRARY_OUTBOX_DECODERS",)


def _library_owner(decoded: JSONDict) -> int:
    user_id = coerce_outbox_int(decoded.get("user_id"), label="user_id")
    if user_id <= 0:
        raise ValidationError("Library event owner must be positive.")
    return user_id


def _people_chat(decoded: JSONDict, event_id: str, timestamp: float) -> Event:
    return PeopleChatChangedEvent(
        user_id=_library_owner(decoded), event_id=event_id, timestamp=timestamp
    )


def _people_directory(decoded: JSONDict, event_id: str, timestamp: float) -> Event:
    if set(decoded) != {"event_id", "timestamp"}:
        raise ValidationError("Invalid directory event.")
    return PeopleDirectoryChangedEvent(event_id=event_id, timestamp=timestamp)


def _memory_library(decoded: JSONDict, event_id: str, timestamp: float) -> Event:
    return MemoryLibraryChangedEvent(
        user_id=_library_owner(decoded), event_id=event_id, timestamp=timestamp
    )


def _chat_presets(decoded: JSONDict, event_id: str, timestamp: float) -> Event:
    return ChatPresetLibraryChangedEvent(
        user_id=_library_owner(decoded), event_id=event_id, timestamp=timestamp
    )


def _studio_presets(decoded: JSONDict, event_id: str, timestamp: float) -> Event:
    return StudioPresetLibraryChangedEvent(
        user_id=_library_owner(decoded), event_id=event_id, timestamp=timestamp
    )


def _skill_library(decoded: JSONDict, event_id: str, timestamp: float) -> Event:
    return SkillLibraryChangedEvent(
        user_id=_library_owner(decoded),
        revision=require_skill_revision(decoded.get("revision")),
        event_id=event_id,
        timestamp=timestamp,
    )


def _conversation_skills(decoded: JSONDict, event_id: str, timestamp: float) -> Event:
    return ConversationSkillsChangedEvent(
        user_id=_library_owner(decoded),
        revision=require_skill_revision(decoded.get("revision")),
        conv_id=coerce_outbox_str(decoded.get("conv_id"), label="conv_id"),
        event_id=event_id,
        timestamp=timestamp,
    )


LIBRARY_OUTBOX_DECODERS: tuple[tuple[str, Callable[[JSONDict, str, float], Event]], ...] = (
    ("PeopleChatChangedEvent", _people_chat),
    ("PeopleDirectoryChangedEvent", _people_directory),
    ("MemoryLibraryChangedEvent", _memory_library),
    ("ChatPresetLibraryChangedEvent", _chat_presets),
    ("StudioPresetLibraryChangedEvent", _studio_presets),
    ("SkillLibraryChangedEvent", _skill_library),
    ("ConversationSkillsChangedEvent", _conversation_skills),
)
