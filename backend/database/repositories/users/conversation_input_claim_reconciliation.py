"""SoAI - Conversation input abandoned claim reconciliation [backend/database/repositories/users/conversation_input_claim_reconciliation.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3
from typing import TYPE_CHECKING

from core.chat.execution_identity import resolve_conversation_input_request_id
from core.errors.exceptions import StateError
from core.model_settings.normalization import resolve_execution_model_sequence
from core.serialization.json import serialize_json_compact_stable
from core.timing.epoch import epoch_ms
from core.validation.integers import is_strict_int
from database.core.query_execution import (
    sync_fetch_all_as_dicts,
    sync_fetch_one_as_dict,
)
from database.repositories.tasks.conversation_interaction_wake import (
    sync_reconcile_terminal_interaction_input_wakes,
)
from database.repositories.users.conversation_input_assistant_recovery import (
    sync_finalize_abandoned_conversation_input_assistants,
)
from database.repositories.users.conversation_input_cancellation_recovery import (
    sync_recover_cancelled_conversation_input,
)
from database.repositories.users.conversation_input_dispatch_holds import (
    sync_release_conversation_input_holds_after_terminal,
)
from database.repositories.users.conversation_input_execution_settings import (
    sync_read_conversation_input_execution_settings,
)
from database.repositories.users.conversation_input_row_mapping import (
    format_conversation_input_row,
)
from database.repositories.users.conversation_input_terminal_events import (
    sync_ensure_conversation_input_terminal_event,
)
from database.repositories.users.conversation_stream_cancellation_state import (
    read_chat_stream_cancellation_request_id_for_input,
)

if TYPE_CHECKING:
    from core.types.json import JSONDict

__all__ = ("sync_reconcile_abandoned_conversation_input_claims",)


def _terminal_state_for_finish_reason(finish_reason: str | None) -> tuple[str, str]:
    if finish_reason == "cancelled":
        return ("cancelled", "cancelled")
    if finish_reason == "error":
        return ("failed", "interrupted_after_finalization")
    return ("completed", "recovered_completed")


def _recover_running_input(
    sqlite_conn: sqlite3.Connection,
    *,
    input_id: str,
    conv_id: str,
    user_id: int,
    request_id: str,
    is_chat_input: bool,
    expected_variant_count: int,
    recovered_at_ms: int,
) -> None:
    assistants, source_message_id = sync_finalize_abandoned_conversation_input_assistants(
        sqlite_conn,
        conv_id=conv_id,
        user_id=user_id,
        request_id=request_id,
        finish_reason="error",
        terminal_reason="Chat stream execution was interrupted during recovery.",
    )
    if not assistants:
        sqlite_conn.execute(
            """
            UPDATE webui_conversation_inputs
            SET state = 'pending', claim_owner = NULL, claim_server_boot_id = NULL,
                claimed_at_ms = NULL, running_at_ms = NULL, updated_at_ms = ?
            WHERE input_id = ? AND state = 'running'
            """,
            (recovered_at_ms, input_id),
        )
        return
    request_ids = {assistant.request_id for assistant in assistants}
    recovery_is_uncertain = (
        len(request_ids) != len(assistants)
        or len(assistants) > expected_variant_count
        or any(assistant.finalized_at_ms is None for assistant in assistants)
    )
    if recovery_is_uncertain:
        terminal_state, terminal_code = ("effect_unknown", "interrupted_effect_unknown")
    else:
        failed_assistant = next(
            (
                assistant
                for assistant in assistants
                if assistant.finish_reason in {"cancelled", "error"}
            ),
            None,
        )
        if failed_assistant is not None:
            terminal_state, terminal_code = _terminal_state_for_finish_reason(
                failed_assistant.finish_reason,
            )
            source_message_id = failed_assistant.message_id
        elif len(assistants) == expected_variant_count:
            terminal_state, terminal_code = ("completed", "recovered_completed")
            final_assistant = next(
                (
                    assistant
                    for assistant in assistants
                    if assistant.model_variant_index == expected_variant_count - 1
                ),
                None,
            )
            if final_assistant is None:
                raise StateError("Recovered final assistant variant is unavailable.")
            source_message_id = final_assistant.message_id
        else:
            sqlite_conn.execute(
                """
                UPDATE webui_conversation_inputs
                SET state = 'pending', claim_owner = NULL, claim_server_boot_id = NULL,
                    claimed_at_ms = NULL, running_at_ms = NULL, updated_at_ms = ?
                WHERE input_id = ? AND state = 'running'
                """,
                (recovered_at_ms, input_id),
            )
            return
    updated = sqlite_conn.execute(
        """
        UPDATE webui_conversation_inputs
        SET state = ?, terminal_code = ?, terminal_args_json = ?,
            terminal_at_ms = ?, updated_at_ms = ?
        WHERE input_id = ? AND state = 'running'
        """,
        (
            terminal_state,
            terminal_code,
            serialize_json_compact_stable({}),
            recovered_at_ms,
            recovered_at_ms,
            input_id,
        ),
    ).rowcount
    if updated != 1:
        raise StateError("Recoverable conversation input changed during reconciliation.")
    sync_ensure_conversation_input_terminal_event(
        sqlite_conn,
        input_id=input_id,
        user_id=user_id,
        conv_id=conv_id,
        source_message_id=source_message_id,
        terminal_state=terminal_state,
        terminal_code=terminal_code,
        created_at_ms=recovered_at_ms,
    )
    sync_release_conversation_input_holds_after_terminal(
        sqlite_conn,
        conv_id=conv_id,
        user_id=user_id,
        request_id=request_id,
        terminal_state=terminal_state,
        is_chat_input=is_chat_input,
    )


def sync_reconcile_abandoned_conversation_input_claims(
    sqlite_conn: sqlite3.Connection,
    claim_owner: str | None = None,
    server_boot_id: str | None = None,
    input_id: str | None = None,
    claim_generation: int | None = None,
) -> list[JSONDict]:
    if (claim_owner is None) != (server_boot_id is None):
        raise StateError("Scoped input recovery requires the complete claim owner.")
    if (input_id is None) != (claim_generation is None):
        raise StateError("Targeted input recovery requires the complete claim identity.")
    if input_id is not None:
        if claim_owner is None or not isinstance(input_id, str) or not input_id.strip():
            raise StateError("Targeted input recovery claim identity is invalid.")
        if not is_strict_int(claim_generation) or claim_generation < 1:
            raise StateError("Targeted input recovery claim identity is invalid.")
    if claim_owner is None:
        sync_reconcile_terminal_interaction_input_wakes(sqlite_conn, resolved_at_ms=epoch_ms())
    rows = sync_fetch_all_as_dicts(
        sqlite_conn.execute(
            """
            SELECT *
            FROM webui_conversation_inputs
            WHERE state IN ('materializing', 'running')
              AND (? IS NULL OR (claim_owner = ? AND claim_server_boot_id = ?))
              AND (? IS NULL OR (input_id = ? AND claim_generation = ?))
            ORDER BY accepted_at_ms ASC, id ASC
            """,
            (
                claim_owner,
                claim_owner,
                server_boot_id,
                input_id,
                input_id,
                claim_generation,
            ),
        ),
    )
    recovered_at_ms = epoch_ms()
    for row in rows:
        claimed_input_id = row.get("input_id")
        state = row.get("state")
        conv_id = row.get("conv_id")
        user_id = row.get("user_id")
        stored_request_id = row.get("request_id")
        if (
            not isinstance(claimed_input_id, str)
            or not isinstance(conv_id, str)
            or not isinstance(user_id, int)
        ):
            raise StateError("Recoverable conversation input identity is invalid.")
        request_id = resolve_conversation_input_request_id(
            claimed_input_id,
            stored_request_id if isinstance(stored_request_id, str) else None,
        )
        cancellation_request_id = read_chat_stream_cancellation_request_id_for_input(
            sqlite_conn,
            user_id,
            conv_id,
            request_id,
        )
        if cancellation_request_id is not None:
            sync_recover_cancelled_conversation_input(
                sqlite_conn,
                input_id=claimed_input_id,
                conv_id=conv_id,
                user_id=user_id,
                request_id=request_id,
                cancellation_request_id=cancellation_request_id,
                recovered_at_ms=recovered_at_ms,
            )
            continue
        if state == "materializing":
            sqlite_conn.execute(
                """
                UPDATE webui_conversation_inputs
                SET state = 'pending', claim_owner = NULL, claim_server_boot_id = NULL,
                    claimed_at_ms = NULL, updated_at_ms = ?
                WHERE input_id = ? AND state = 'materializing'
                """,
                (recovered_at_ms, claimed_input_id),
            )
            continue
        if not isinstance(stored_request_id, str) or not stored_request_id:
            raise StateError("Recoverable running input request id is invalid.")
        model_settings = sync_read_conversation_input_execution_settings(
            sqlite_conn,
            claimed_input_id,
        ).model_settings
        _recover_running_input(
            sqlite_conn,
            input_id=claimed_input_id,
            conv_id=conv_id,
            user_id=user_id,
            request_id=request_id,
            is_chat_input=row.get("transport_origin") == "chat",
            expected_variant_count=len(resolve_execution_model_sequence(model_settings)),
            recovered_at_ms=recovered_at_ms,
        )
    recovered_input_ids = [row.get("input_id") for row in rows]
    if claim_owner is None:
        recovered_input_ids.extend(
            _finalize_terminal_effect_unknown_assistant_streams(sqlite_conn),
        )
    recovered_rows: list[JSONDict] = []
    for recovered_input_id in recovered_input_ids:
        if not isinstance(recovered_input_id, str):
            raise StateError("Recovered conversation input identity is invalid.")
        updated = sync_fetch_one_as_dict(
            sqlite_conn.execute(
                "SELECT * FROM webui_conversation_inputs WHERE input_id = ? LIMIT 1",
                (recovered_input_id,),
            ),
        )
        if updated is None:
            raise StateError("Recovered conversation input is unavailable.")
        formatted = format_conversation_input_row(updated)
        if formatted is None:
            raise StateError("Recovered conversation input is unavailable.")
        recovered_rows.append(formatted)
    return recovered_rows


def _finalize_terminal_effect_unknown_assistant_streams(
    sqlite_conn: sqlite3.Connection,
) -> list[str]:
    rows = sync_fetch_all_as_dicts(
        sqlite_conn.execute(
            """
            SELECT input.input_id, input.conv_id, input.user_id, input.request_id
            FROM webui_conversation_inputs AS input
            WHERE input.state = 'effect_unknown'
              AND input.terminal_code = 'dispatcher_exit_effect_unknown'
              AND input.request_id IS NOT NULL
              AND EXISTS (
                  SELECT 1
                  FROM webui_messages AS assistant
                  WHERE assistant.conv_id = input.conv_id
                    AND assistant.role = 'assistant'
                    AND assistant.finalized_at_ms IS NULL
                    AND (assistant.request_id = input.request_id
                         OR assistant.request_id GLOB input.request_id || ':variant:[0-9]*')
              )
            ORDER BY input.terminal_at_ms ASC, input.id ASC
            """,
        ),
    )
    finalized_input_ids: list[str] = []
    for row in rows:
        input_id = row.get("input_id")
        conv_id = row.get("conv_id")
        user_id = row.get("user_id")
        request_id = row.get("request_id")
        if not isinstance(input_id, str) or not isinstance(conv_id, str):
            raise StateError("Terminal conversation input identity is invalid.")
        if not is_strict_int(user_id):
            raise StateError("Terminal conversation input identity is invalid.")
        if not isinstance(request_id, str) or not request_id:
            raise StateError("Terminal conversation input identity is invalid.")
        assistants, _source_message_id = sync_finalize_abandoned_conversation_input_assistants(
            sqlite_conn,
            conv_id=conv_id,
            user_id=user_id,
            request_id=request_id,
            finish_reason="error",
            terminal_reason="Chat stream execution was interrupted during recovery.",
        )
        if not assistants or all(assistant.finalized_at_ms is not None for assistant in assistants):
            raise StateError(
                "Interrupted terminal conversation assistant stream was not finalized."
            )
        finalized_input_ids.append(input_id)
    return finalized_input_ids
