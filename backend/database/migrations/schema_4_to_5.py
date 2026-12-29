"""SoAI - Durable task record schema boundary [backend/database/migrations/schema_4_to_5.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.errors.exceptions import StateError
from core.tasks.enums import TASK_STATUS_SQL_VALUES
from core.tasks.status_policy import ACTIVE_TASK_STATUS_VALUES
from database.schema_scripts.auth_failure_buckets import apply_auth_failure_buckets_schema
from database.schema_scripts.conversation_attachments import (
    ATTACHMENT_UPLOAD_ORIGIN_COLUMN_SQL,
    ATTACHMENT_VISION_POLICY_COLUMN_SQL,
    apply_conversation_attachment_withdrawals_schema,
)
from database.schema_scripts.conversation_inputs import CHAT_INPUT_INTENT_FINGERPRINT_COLUMN_SQL
from database.schema_scripts.metrics_files_tasks import FILE_ANONYMOUS_OWNER_COLUMN_SQL
from database.schema_scripts.models_schema import external_providers_schema_sql
from database.schema_scripts.notifications import apply_notifications_schema
from database.schema_scripts.people_chat import apply_people_chat_schema
from database.schema_scripts.studio_deletions import apply_studio_deletions_schema
from database.schema_scripts.studio_history_search import (
    apply_studio_history_search_schema,
    backfill_studio_history_search,
)
from database.schema_scripts.translation_workspace import apply_translation_workspace_schema
from database.schema_scripts.unified_tasks import (
    build_sql_check_clause,
    index_existing_private_image_assets,
    unified_tasks_indexes_sql,
    unified_tasks_table_sql,
)
from database.schema_scripts.webui_presets_schema import apply_webui_presets_schema
from database.sql.script import execute_sql_script

if TYPE_CHECKING:
    import sqlite3

    from core.logging.protocols import LoggerProtocol
    from core.tasks.type_catalog import TaskTypeCatalog

__all__ = ("migrate_database_schema_4_to_5",)


def migrate_database_schema_4_to_5(
    connection: sqlite3.Connection,
    logger: LoggerProtocol,
    *,
    task_catalog: TaskTypeCatalog,
) -> None:
    del logger
    foreign_keys = connection.execute("PRAGMA foreign_keys").fetchone()
    if not connection.in_transaction or foreign_keys is None or foreign_keys[0] != 0:
        raise StateError("The task-table migration requires an isolated schema transaction.")
    connection.execute(
        "CREATE TEMP TABLE saved_providers AS SELECT * FROM models_external_providers"
    )
    connection.execute("DROP TABLE models_external_providers")
    execute_sql_script(connection, external_providers_schema_sql())
    connection.execute("INSERT INTO models_external_providers SELECT * FROM saved_providers")
    connection.execute("DROP TABLE temp.saved_providers")
    connection.execute(
        unified_tasks_table_sql(
            "unified_tasks_schema_5",
            build_sql_check_clause(task_catalog.values),
            build_sql_check_clause(TASK_STATUS_SQL_VALUES),
        )
    )
    if (
        connection.execute("PRAGMA table_xinfo(unified_tasks)").fetchall()
        != connection.execute("PRAGMA table_xinfo(unified_tasks_schema_5)").fetchall()[:-3]
    ):
        raise StateError("The released task table does not match the schema-five column layout.")
    released_columns = """task_id, task_type, status, user_id, owner_id, owner_type,
        cancellation_id, created_at_ms, updated_at_ms, completed_at_ms, ttl_ms, poll_interval_ms,
        progress_current, progress_total, status_message, progress_details, metadata, result,
        error_code, error_message, orchestration_state, cancellation_requested_at_ms, error_type,
        public_error_message"""
    connection.execute(f"""INSERT INTO unified_tasks_schema_5 ({released_columns})
        SELECT {released_columns} FROM unified_tasks""")
    connection.execute("DROP TABLE unified_tasks")
    connection.execute("ALTER TABLE unified_tasks_schema_5 RENAME TO unified_tasks")
    execute_sql_script(
        connection, unified_tasks_indexes_sql(build_sql_check_clause(ACTIVE_TASK_STATUS_VALUES))
    )
    connection.execute(index_existing_private_image_assets())
    apply_translation_workspace_schema(connection)
    apply_people_chat_schema(connection)
    apply_studio_deletions_schema(connection)
    apply_studio_history_search_schema(connection)
    backfill_studio_history_search(connection)
    _rebuild_schema_four_notifications(connection)
    _rebuild_schema_four_alert_state(connection)
    connection.execute(
        "ALTER TABLE plugins_catalog ADD COLUMN model_discovery TEXT CHECK(model_discovery IS NULL OR json_valid(model_discovery))"
    )
    connection.execute(
        f"ALTER TABLE webui_conversation_attachments ADD COLUMN {ATTACHMENT_UPLOAD_ORIGIN_COLUMN_SQL}"
    )
    connection.execute(
        f"ALTER TABLE webui_conversation_attachments ADD COLUMN {ATTACHMENT_VISION_POLICY_COLUMN_SQL}"
    )

    apply_conversation_attachment_withdrawals_schema(connection)
    connection.execute(
        f"ALTER TABLE webui_conversation_inputs ADD COLUMN {CHAT_INPUT_INTENT_FINGERPRINT_COLUMN_SQL}"
    )
    connection.execute(f"ALTER TABLE files_catalog ADD COLUMN {FILE_ANONYMOUS_OWNER_COLUMN_SQL}")
    _unify_schema_four_chat_presets(connection)


def _unify_schema_four_chat_presets(connection: sqlite3.Connection) -> None:
    apply_webui_presets_schema(connection)
    connection.execute("""INSERT INTO webui_presets (
        id, user_id, scope, name, name_key, sections_json, revision, created_at_ms, modified_at_ms
    ) SELECT id, user_id, 'chat', name, name_key, sections_json, revision,
        created_at_ms, modified_at_ms
    FROM webui_chat_presets""")
    source_count = connection.execute("SELECT count(*) FROM webui_chat_presets").fetchone()
    migrated_count = connection.execute("SELECT count(*) FROM webui_presets").fetchone()
    if source_count is None or migrated_count is None or source_count[0] != migrated_count[0]:
        raise StateError("The chat preset migration did not preserve every stored preset.")
    connection.execute("DROP INDEX idx_webui_chat_presets_user_list")
    connection.execute("DROP TABLE webui_chat_presets")


def _rebuild_schema_four_notifications(connection: sqlite3.Connection) -> None:
    connection.execute("ALTER TABLE webui_notifications RENAME TO webui_notifications_schema_4")
    connection.execute("DROP INDEX idx_webui_notifications_user_created")
    connection.execute("DROP INDEX idx_webui_notifications_user_read")
    apply_notifications_schema(connection)
    connection.execute("""INSERT INTO webui_notifications (
        id, user_id, type, title, message, source, link_json, created_at_ms, read_at_ms
    ) SELECT id, user_id, type, title, message, source, link_json, created_at_ms, read_at_ms
    FROM webui_notifications_schema_4""")
    connection.execute("DROP TABLE webui_notifications_schema_4")


def _rebuild_schema_four_alert_state(connection: sqlite3.Connection) -> None:
    connection.execute(
        "ALTER TABLE webui_notification_alert_state RENAME TO webui_notification_alert_state_schema_4"
    )
    connection.execute("DROP INDEX idx_webui_notification_alert_state_updated_at")
    apply_auth_failure_buckets_schema(connection)
    connection.execute("""INSERT INTO webui_notification_alert_state (
        alert_id, last_emitted_at_ms, pending_count, updated_at_ms
    ) SELECT alert_id, last_emitted_at_ms, pending_count, updated_at_ms
    FROM webui_notification_alert_state_schema_4""")
    connection.execute("DROP TABLE webui_notification_alert_state_schema_4")
