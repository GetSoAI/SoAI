"""SoAI - Conversation input dispatch holds after user interrupts [backend/database/repositories/users/conversation_input_dispatch_holds.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3

from core.timing.epoch import epoch_ms
from database.repositories.users.conversation_input_constants import CONVERSATION_INPUT_HELD_SQL
from database.repositories.users.conversation_stream_cancellation_state import (
    sync_has_chat_stream_cancellation_for_input,
)

__all__ = (
    "sync_hold_pending_conversation_prompts",
    "sync_release_conversation_input_holds",
    "sync_release_conversation_input_holds_after_terminal",
)


def sync_hold_pending_conversation_prompts(
    conn: sqlite3.Connection,
    conv_id: str,
    user_id: int,
) -> int:
    updated_at_ms = epoch_ms()
    cursor = conn.execute(
        f"""
        UPDATE webui_conversation_inputs
        SET source_metadata_json = json_set(source_metadata_json, '$.dispatch_held', json('true')),
            updated_at_ms = ?
        WHERE conv_id = ? AND user_id = ?
          AND state = 'pending'
          AND input_type = 'prompt'
          AND transport_origin = 'chat'
          AND regeneration_request_json IS NULL
          AND NOT ({CONVERSATION_INPUT_HELD_SQL})
          AND conversation_generation = (
              SELECT input_generation
              FROM webui_conversations
              WHERE id = webui_conversation_inputs.conv_id
                AND user_id = webui_conversation_inputs.user_id
          )
        """,
        (updated_at_ms, conv_id, user_id),
    )
    return cursor.rowcount


def sync_release_conversation_input_holds(
    conn: sqlite3.Connection,
    conv_id: str,
    user_id: int,
) -> int:
    updated_at_ms = epoch_ms()
    cursor = conn.execute(
        f"""
        UPDATE webui_conversation_inputs
        SET source_metadata_json = json_remove(source_metadata_json, '$.dispatch_held'),
            updated_at_ms = ?
        WHERE conv_id = ? AND user_id = ?
          AND state = 'pending'
          AND {CONVERSATION_INPUT_HELD_SQL}
        """,
        (updated_at_ms, conv_id, user_id),
    )
    return cursor.rowcount


def sync_release_conversation_input_holds_after_terminal(
    conn: sqlite3.Connection,
    *,
    conv_id: str,
    user_id: int,
    request_id: str | None,
    terminal_state: str,
    is_chat_input: bool,
) -> None:
    completes_follow_up = terminal_state == "completed" or (
        terminal_state == "failed" and is_chat_input
    )
    if completes_follow_up and not (
        request_id is not None
        and sync_has_chat_stream_cancellation_for_input(conn, user_id, conv_id, request_id)
    ):
        sync_release_conversation_input_holds(conn, conv_id, user_id)
