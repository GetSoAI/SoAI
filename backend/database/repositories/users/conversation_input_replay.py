"""SoAI - Durable conversation input replay verification [backend/database/repositories/users/conversation_input_replay.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.errors.exceptions import ConflictError, StateError
from core.serialization.json_parsing import parse_json_dict
from database.repositories.users.chat_prompt_history import sync_verify_chat_prompt_replay
from database.repositories.users.conversation_input_admission import chat_input_source_key
from database.repositories.users.conversation_input_claims import (
    attach_conversation_input_dispatch_state,
)
from database.repositories.users.conversation_input_fingerprint import (
    build_chat_input_intent_fingerprint,
    build_conversation_input_content_fingerprint,
)
from database.repositories.users.conversation_input_row_mapping import format_conversation_input_row
from database.repositories.users.conversation_input_transition_resolution import (
    read_conversation_input_by_source_key,
)

if TYPE_CHECKING:
    import sqlite3

    from core.conversations.chat_input_intent import ChatInputIntent
    from core.types.json import JSONDict
    from database.core.sqlite_values import SQLiteRowDict

__all__ = ("read_legacy_replay_settings", "resolve_input_replay", "sync_read_chat_input_replay")


def resolve_input_replay(
    sqlite_conn: sqlite3.Connection,
    *,
    conv_id: str,
    existing: SQLiteRowDict | None,
    client_id: str | None,
    client_request_id: str | None,
    content_fingerprint: str | None,
    require_legacy_match: bool = True,
    prompt_history_text: str | None,
    chat_intent_fingerprint: str | None,
) -> JSONDict | None:
    if existing is None:
        return None
    _require_submission_identity(existing, conv_id, client_id, client_request_id)
    stored_intent = existing.get("chat_intent_fingerprint")
    if stored_intent is not None:
        matches = stored_intent == chat_intent_fingerprint
    else:
        if content_fingerprint is None:
            return None
        matches = existing.get("content_fingerprint") == content_fingerprint
    if not matches:
        if stored_intent is None and not require_legacy_match:
            return None
        raise ConflictError("Conversation input source key fingerprint conflict.")
    existing_input_id = existing.get("input_id")
    if not isinstance(existing_input_id, str):
        raise StateError("Conversation input identity is invalid.")
    stored_prompt_history_fingerprint = existing.get("prompt_history_fingerprint")
    if stored_prompt_history_fingerprint is not None and not isinstance(
        stored_prompt_history_fingerprint, str
    ):
        raise StateError("Conversation input prompt history fingerprint is invalid.")
    sync_verify_chat_prompt_replay(
        sqlite_conn,
        source_input_id=existing_input_id,
        expected_text=prompt_history_text,
        stored_fingerprint=stored_prompt_history_fingerprint,
    )
    return _format_replayed_input(sqlite_conn, existing)


def _require_submission_identity(
    existing: SQLiteRowDict, conv_id: str, client_id: str | None, client_request_id: str | None
) -> None:
    if (
        existing.get("conv_id") != conv_id
        or existing.get("client_id") != client_id
        or existing.get("client_request_id") != client_request_id
    ):
        raise ConflictError("Conversation input source key belongs to another submission.")


def _format_replayed_input(sqlite_conn: sqlite3.Connection, existing: SQLiteRowDict) -> JSONDict:
    formatted = format_conversation_input_row(existing)
    if formatted is None:
        raise StateError("Conversation input missing after idempotent lookup.")
    return attach_conversation_input_dispatch_state(sqlite_conn, formatted)


def sync_read_chat_input_replay(
    sqlite_conn: sqlite3.Connection,
    conv_id: str,
    user_id: int,
    client_id: str,
    client_request_id: str,
    intent: ChatInputIntent | None,
) -> JSONDict | None:
    source_key = chat_input_source_key(conv_id, client_id, client_request_id)
    existing = read_conversation_input_by_source_key(
        sqlite_conn, user_id=user_id, transport_origin="chat", source_key=source_key
    )
    if existing is None:
        return None
    if intent is None:
        _require_submission_identity(existing, conv_id, client_id, client_request_id)
        return _format_replayed_input(sqlite_conn, existing)
    return resolve_input_replay(
        sqlite_conn,
        conv_id=conv_id,
        existing=existing,
        client_id=client_id,
        client_request_id=client_request_id,
        content_fingerprint=(
            build_conversation_input_content_fingerprint(
                input_type=intent.input_type,
                text=intent.text or "",
                attachment_content=intent.attachment_content,
                model_settings=read_legacy_replay_settings(existing, intent.input_type),
                source_metadata=intent.source_metadata,
                media_descriptors=[],
            )
            if existing.get("chat_intent_fingerprint") is None
            else None
        ),
        require_legacy_match=False,
        prompt_history_text=intent.prompt_history_text,
        chat_intent_fingerprint=build_chat_input_intent_fingerprint(intent),
    )


def read_legacy_replay_settings(existing: SQLiteRowDict, input_type: str) -> JSONDict | None:
    settings = existing.get("model_settings_json")
    if input_type != "prompt" or settings is None:
        return None
    if not isinstance(settings, str):
        raise StateError("Stored conversation input settings are invalid.")
    return parse_json_dict(settings, field="model_settings_json")
