"""SoAI - Queue ownership checks for attachment cleanup [backend/database/repositories/users/conversation_attachment_cleanup_eligibility.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from database.repositories.users.conversation_input_constants import TERMINAL_INPUT_STATES

__all__ = ("attachment_input_reclaimable_sql",)


def attachment_input_reclaimable_sql(attachment_alias: str) -> str:
    terminal_states = ", ".join(f"'{state}'" for state in sorted(TERMINAL_INPUT_STATES))
    return f"""
        AND (
            {attachment_alias}.conversation_input_id IS NULL
            OR EXISTS (
                SELECT 1 FROM webui_conversation_inputs AS input
                WHERE input.input_id = {attachment_alias}.conversation_input_id
                  AND input.conv_id = {attachment_alias}.conv_id
                  AND input.user_id = {attachment_alias}.user_id
                  AND input.state IN ({terminal_states})
            )
        )
    """
