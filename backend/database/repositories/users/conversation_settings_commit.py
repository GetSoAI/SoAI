"""SoAI - Atomic conversation settings and defaults commit [backend/database/repositories/users/conversation_settings_commit.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3

from core.chat.conversation_defaults import read_chat_conversation_defaults_model_settings
from core.conversations.settings_commit import ConversationSettingsCommitResult
from core.errors.exceptions import ConflictError, StateError
from core.openai.model_settings_validation import validate_model_settings
from core.serialization.json import serialize_json_compact_stable_strict
from core.timing.epoch import epoch_ms
from core.types.json import JSONDict, JSONValue
from core.types.json_value import copy_json_dict
from database.repositories.users.conversation_event_outbox import (
    sync_enqueue_conversation_updated_event,
)
from database.repositories.users.conversation_sync_operations import sync_get_conversation
from database.repositories.users.conversation_versioning import NEXT_LAST_MODIFIED_SQL
from database.repositories.users.user_preference_mutations import (
    sync_read_user_preferences,
    sync_replace_conversation_defaults_model_settings,
)
from database.repositories.users.user_sync_queries import sync_get_human_user_by_id

__all__ = ("sync_commit_conversation_settings",)


_ENABLEMENT_SWITCHES = (("mcp", "tools_enabled"), ("prompts", "soai_system_prompt_enabled"))


def _read_switch(settings: JSONDict, section: str, switch: str) -> JSONValue:
    section_settings = settings.get(section)
    return section_settings.get(switch) if isinstance(section_settings, dict) else None


def _defaults_snapshot(
    settings: JSONDict, *, previous_settings: JSONDict, previous_defaults: JSONDict
) -> JSONDict:
    sanitized = copy_json_dict(settings)
    sanitized.pop("workspace_path", None)
    for section, switch in _ENABLEMENT_SWITCHES:
        section_settings = sanitized.get(section)
        if (
            not isinstance(section_settings, dict)
            or section_settings.get(switch) is not False
            or _read_switch(previous_settings, section, switch) is not False
        ):
            continue
        section_settings.pop(switch)
        remembered = _read_switch(previous_defaults, section, switch)
        if remembered is not None:
            section_settings[switch] = remembered
    return sanitized


def _remember_for_new_conversations(
    conn: sqlite3.Connection, user_id: int, settings: JSONDict, previous_settings: JSONDict
) -> None:
    previous_defaults = read_chat_conversation_defaults_model_settings(
        sync_read_user_preferences(conn, user_id)
    )
    preferences = sync_replace_conversation_defaults_model_settings(
        conn,
        user_id,
        _defaults_snapshot(
            settings,
            previous_settings=previous_settings,
            previous_defaults=previous_defaults or {},
        ),
    )
    if preferences is None:
        raise StateError("Conversation owner disappeared during settings commit.")


def _require_last_modified_at_ms(conversation: JSONDict) -> int:
    value = conversation.get("last_modified_at_ms")
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise StateError("Committed conversation has invalid last_modified_at_ms.")
    return value


def sync_commit_conversation_settings(
    conn: sqlite3.Connection,
    conv_id: str,
    user_id: int,
    new_settings: JSONDict,
    expected_workspace_revision: int | None = None,
    *,
    use_for_new_conversations: bool = True,
) -> ConversationSettingsCommitResult | None:
    validated_settings = validate_model_settings(new_settings)
    existing = sync_get_conversation(conn, conv_id, user_id)
    if existing is None:
        return None
    existing_settings = validate_model_settings(existing.get("model_settings"))
    if expected_workspace_revision is None:
        if "workspace_path" in existing_settings:
            validated_settings["workspace_path"] = existing_settings["workspace_path"]
        else:
            validated_settings.pop("workspace_path", None)
    else:
        account = sync_get_human_user_by_id(conn, user_id)
        if account is None or account.get("identity_revision") != expected_workspace_revision:
            raise ConflictError("The account workspace changed. Refresh and retry.")
    conversation_changed = existing_settings != validated_settings
    update_time = int(epoch_ms())
    if conversation_changed:
        updated = conn.execute(
            f"""UPDATE webui_conversations
                SET model_settings = ?, last_modified_at_ms = {NEXT_LAST_MODIFIED_SQL}
                WHERE id = ? AND user_id = ?""",
            (
                serialize_json_compact_stable_strict(validated_settings),
                update_time,
                update_time,
                conv_id,
                user_id,
            ),
        ).rowcount
        if updated != 1:
            raise StateError("Conversation disappeared during settings commit.")
    if use_for_new_conversations:
        _remember_for_new_conversations(conn, user_id, validated_settings, existing_settings)
    authoritative = sync_get_conversation(conn, conv_id, user_id)
    if authoritative is None:
        raise StateError("Conversation disappeared after settings commit.")
    if conversation_changed:
        sync_enqueue_conversation_updated_event(
            conn,
            created_at_ms=update_time,
            user_id=user_id,
            conv_id=conv_id,
            last_modified_at_ms=_require_last_modified_at_ms(authoritative),
            model_settings=validated_settings,
        )
    return ConversationSettingsCommitResult(
        conversation=authoritative,
        conversation_changed=conversation_changed,
    )
