"""SoAI - Database schema migration from 3 to 4 [backend/database/migrations/schema_3_to_4.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3
from typing import TYPE_CHECKING

from database.schema_scripts.agent_prompt_replay import AGENT_PROMPT_REPLAY_SCHEMA_V4
from database.schema_scripts.conversation_attachments import (
    ATTACHMENT_MISSING_CAPABILITIES_COLUMN_SQL,
)
from database.schema_scripts.notifications import apply_notifications_schema
from database.schema_scripts.skills import apply_skills_schema
from database.schema_scripts.webui_chat_storage_schema import (
    CONVERSATION_TITLE_AUTO_UPDATE_ALLOWED_COLUMN_SQL,
)
from database.sql.script import execute_sql_script

if TYPE_CHECKING:
    from core.logging.protocols import LoggerProtocol

__all__ = ("migrate_database_schema_3_to_4",)


_SCHEMA_4_NOTIFICATION_TEMPLATE_PARAMS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("api_rate_limit_applied_message", ("failureCount", "scopeLabel")),
    ("api_rate_limit_applied_title", ("scopeLabel",)),
    ("ask_user_required_message", ()),
    ("ask_user_required_title", ()),
    ("automation_completed_message", ("automationTitle",)),
    ("automation_completed_message_generic", ()),
    ("automation_completed_title", ()),
    ("automation_failed_message", ("automationTitle",)),
    ("automation_failed_message_generic", ()),
    ("automation_failed_message_with_status", ("automationTitle", "statusMessage")),
    ("automation_failed_message_with_status_generic", ("statusMessage",)),
    ("automation_failed_title", ()),
    ("backup_operation_failed_message", ("failureCount", "operationLabel")),
    ("backup_operation_failed_title", ("operationLabel",)),
    ("calendar_invite_update_message", ("start", "summary")),
    ("calendar_invite_update_title", ("accountLabel",)),
    ("calendar_reminder_due_message", ("start", "summary")),
    ("calendar_reminder_due_title", ("accountLabel",)),
    ("calendar_reminder_missed_message", ("start", "summary")),
    ("calendar_reminder_missed_title", ("accountLabel",)),
    ("calendar_sync_failure_message", ("reason",)),
    ("calendar_sync_failure_title", ("accountLabel",)),
    ("low_disk_space_message", ("deficit", "operationLabel")),
    ("low_disk_space_title", ("operationLabel",)),
    ("mail_new_message", ("from", "subject")),
    ("mail_new_title", ("accountLabel",)),
    ("openai_quota_exhausted_message", ("keyLabel", "windowLabel")),
    ("openai_quota_exhausted_title", ("keyLabel",)),
    ("mail_sync_failure_message", ("reason",)),
    ("mail_sync_failure_title", ("accountLabel",)),
    ("messaging_account_degraded_message", ("accountLabel", "providerLabel")),
    ("messaging_account_degraded_title", ()),
    ("messaging_account_recovered_message", ("accountLabel", "providerLabel")),
    ("messaging_account_recovered_title", ()),
    ("plugin_backend_update_message", ("pluginName",)),
    ("plugin_backend_update_title", ()),
    ("plugin_circuit_breaker_tripped_message", ("pluginName",)),
    ("plugin_circuit_breaker_tripped_title", ()),
    ("vault_secret_request_required_message", ()),
    ("vault_secret_request_required_title", ()),
    ("security_login_throttle_message", ("attemptCount", "windowMinutes")),
    ("security_login_throttle_title", ()),
    ("tool_approval_required_message", ("toolName",)),
    ("tool_approval_required_title", ()),
)


def migrate_database_schema_3_to_4(
    connection: sqlite3.Connection,
    logger: LoggerProtocol,
) -> None:
    del logger
    connection.execute(
        """ALTER TABLE webui_agent_turns ADD COLUMN prompt_replay_start_iteration INTEGER
        NOT NULL DEFAULT 0 CHECK(prompt_replay_start_iteration >= 0)"""
    )
    connection.execute(
        "UPDATE webui_agent_turns SET prompt_replay_start_iteration = iteration_index + 1"
    )
    connection.execute(
        f"ALTER TABLE webui_conversations ADD COLUMN {CONVERSATION_TITLE_AUTO_UPDATE_ALLOWED_COLUMN_SQL}"
    )
    connection.execute(
        f"ALTER TABLE webui_conversation_attachments ADD COLUMN {ATTACHMENT_MISSING_CAPABILITIES_COLUMN_SQL}"
    )
    execute_sql_script(connection, AGENT_PROMPT_REPLAY_SCHEMA_V4)
    _rebuild_schema_three_notifications(connection)
    apply_skills_schema(connection)
    connection.execute("""INSERT INTO webui_skill_snapshots
        (user_id, conv_id, input_id, root_input_id, selection_revision)
        SELECT user_id, conv_id, input_id, input_id, 0 FROM webui_conversation_inputs""")


def _rebuild_schema_three_notifications(connection: sqlite3.Connection) -> None:
    connection.execute("ALTER TABLE webui_notifications RENAME TO webui_notifications_schema_3")
    connection.execute("DROP INDEX idx_webui_notifications_user_created")
    connection.execute("DROP INDEX idx_webui_notifications_user_read")
    apply_notifications_schema(connection, template_contract=_SCHEMA_4_NOTIFICATION_TEMPLATE_PARAMS)
    connection.execute("""INSERT INTO webui_notifications (
        id, user_id, type, title, message, source, link_json, created_at_ms, read_at_ms
    ) SELECT id, user_id, type, title, message, source, link_json, created_at_ms, read_at_ms
    FROM webui_notifications_schema_3""")
    connection.execute("DROP TABLE webui_notifications_schema_3")
