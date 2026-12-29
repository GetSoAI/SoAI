"""SoAI - Canonical unified task table and indexes [backend/database/schema_scripts/unified_tasks.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import Literal

from core.studio.history_search import STUDIO_IMAGE_SCOPE
from core.tasks.type_catalog import (
    TASK_TYPE_IMAGE_EDIT,
    TASK_TYPE_IMAGE_GENERATION,
    TASK_TYPE_IMAGE_VARIATION,
)
from core.validation.epoch import EPOCH_MS_MIN

__all__ = (
    "build_sql_check_clause",
    "index_existing_private_image_assets",
    "unified_tasks_indexes_sql",
    "unified_tasks_table_sql",
    "TERMINAL_RESOURCE_CLEANUP_PREDICATE",
    "STUDIO_TASK_HISTORY_PREDICATE",
    "studio_image_history_predicate",
    "studio_image_recovery_predicate",
    "studio_history_scope_sql",
    "studio_account_cleanup_predicate",
    "STUDIO_TASK_HISTORY_INDEX",
    "STUDIO_ACCOUNT_CLEANUP_INDEX",
)

STUDIO_ACCOUNT_CLEANUP_INDEX = "idx_unified_tasks_studio_account_cleanup"
STUDIO_TASK_HISTORY_INDEX = "idx_unified_tasks_studio_history"

STUDIO_TASK_HISTORY_PREDICATE = "CASE WHEN json_valid(metadata) THEN json_type(metadata, '$.studio_submission') = 'object' ELSE 0 END"
TERMINAL_RESOURCE_CLEANUP_PREDICATE = "resource_cleanup_pending = 1"


def studio_history_scope_sql(metadata: str = "metadata") -> str:
    return f"json_extract({metadata}, '$.studio_history.scope')"


def studio_image_history_predicate() -> str:
    return (
        f"{STUDIO_TASK_HISTORY_PREDICATE} AND {studio_history_scope_sql()} = '{STUDIO_IMAGE_SCOPE}'"
    )


def studio_image_recovery_predicate() -> str:
    return f"""{STUDIO_TASK_HISTORY_PREDICATE}
        AND ({studio_history_scope_sql()} = '{STUDIO_IMAGE_SCOPE}'
             OR (json_type(metadata, '$.studio_history.scope') IS NULL
                 AND (json_type(metadata, '$.studio_history') IS NULL
                      OR json_type(metadata, '$.studio_history') = 'object')
                 AND json_type(metadata, '$.image_recipe') = 'object'))"""


def studio_account_cleanup_predicate() -> str:
    return f"""{STUDIO_TASK_HISTORY_PREDICATE} AND
    CASE WHEN json_valid(metadata) THEN json_type(metadata, '$.image_record_rejected') IS NULL ELSE 0 END"""


def build_sql_check_clause(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{value}'" for value in values)


def unified_tasks_table_sql(
    table_name: Literal["unified_tasks", "unified_tasks_schema_5"],
    task_type_check: str,
    task_status_check: str,
) -> str:
    return f"""
        CREATE TABLE IF NOT EXISTS {table_name} (
            task_id TEXT PRIMARY KEY,
            task_type TEXT NOT NULL CHECK(task_type IN ({task_type_check})),
            status TEXT NOT NULL CHECK(status IN ({task_status_check})),
            user_id INTEGER NOT NULL,
            owner_id TEXT NOT NULL,
            owner_type TEXT NOT NULL CHECK(owner_type IN ('mcp_client', 'http_request', 'conversation', 'system', 'hardware_soaibench')),
            cancellation_id TEXT NOT NULL,
            created_at_ms INTEGER NOT NULL CHECK(created_at_ms >= {EPOCH_MS_MIN}),
            updated_at_ms INTEGER NOT NULL CHECK(updated_at_ms >= {EPOCH_MS_MIN}),
            completed_at_ms INTEGER,
            ttl_ms INTEGER CHECK(ttl_ms IS NULL OR ttl_ms > 0),
            poll_interval_ms INTEGER NOT NULL DEFAULT 1000 CHECK(poll_interval_ms > 0),
            progress_current INTEGER CHECK(progress_current IS NULL OR progress_current >= 0),
            progress_total INTEGER CHECK(progress_total IS NULL OR progress_total >= 0),
            status_message TEXT,
            progress_details TEXT,
            metadata TEXT CHECK(metadata IS NULL OR json_valid(metadata)),
            result TEXT CHECK(result IS NULL OR json_valid(result)),
            error_code INTEGER,
            error_message TEXT,
            orchestration_state TEXT CHECK(orchestration_state IS NULL OR json_valid(orchestration_state)),
            cancellation_requested_at_ms INTEGER,
            error_type TEXT,
            public_error_message TEXT CHECK(public_error_message IS NULL OR (status = 'failed' AND length(trim(public_error_message)) > 0)),
            resource_cleanup_pending INTEGER NOT NULL DEFAULT 0 CHECK(resource_cleanup_pending IN (0, 1)),
            studio_title TEXT CHECK(studio_title IS NULL OR length(studio_title) BETWEEN 1 AND 50),
            studio_title_revision INTEGER NOT NULL DEFAULT 0 CHECK(studio_title_revision >= 0)
        ) STRICT;
    """


def unified_tasks_indexes_sql(active_task_status_check: str) -> str:
    image_record = (
        """SELECT NEW.task_id AS task_id, NEW.task_type AS task_type, NEW.metadata AS metadata,
                  NEW.orchestration_state AS orchestration_state, NEW.result AS result"""
    )
    capture = _index_private_image_assets(image_record, ignore_existing=True)
    current_keys = _private_image_asset_keys(image_record)
    return f"""
        CREATE INDEX IF NOT EXISTS {STUDIO_TASK_HISTORY_INDEX}
            ON unified_tasks(user_id, {studio_history_scope_sql()}, created_at_ms DESC, task_id DESC)
            WHERE {STUDIO_TASK_HISTORY_PREDICATE};
        CREATE INDEX IF NOT EXISTS {STUDIO_ACCOUNT_CLEANUP_INDEX}
            ON unified_tasks(user_id, task_id) WHERE {studio_account_cleanup_predicate()};
        CREATE INDEX IF NOT EXISTS idx_unified_tasks_resource_cleanup
            ON unified_tasks(task_id) WHERE {TERMINAL_RESOURCE_CLEANUP_PREDICATE};
        CREATE INDEX IF NOT EXISTS idx_unified_tasks_user_status ON unified_tasks(user_id, status);
        CREATE TABLE IF NOT EXISTS studio_output_archive (
            task_id TEXT NOT NULL REFERENCES unified_tasks(task_id) ON DELETE CASCADE,
            output_index INTEGER NOT NULL CHECK(output_index >= 0),
            outcome TEXT NOT NULL CHECK(json_valid(outcome)),
            execution_snapshot TEXT NOT NULL CHECK(json_valid(execution_snapshot)),
            PRIMARY KEY(task_id, output_index)
        ) STRICT, WITHOUT ROWID;
        CREATE TABLE IF NOT EXISTS studio_follow_up_upscales (
            task_id TEXT NOT NULL REFERENCES unified_tasks(task_id) ON DELETE CASCADE,
            output_index INTEGER NOT NULL CHECK(output_index >= 0),
            state TEXT NOT NULL CHECK(state IN ('pending', 'admitted', 'failed', 'cancelled')),
            child_task_id TEXT CHECK((state = 'admitted') = (child_task_id IS NOT NULL)),
            error TEXT CHECK((state = 'failed') = (error IS NOT NULL) AND (error IS NULL OR json_valid(error))),
            updated_at_ms INTEGER NOT NULL CHECK(updated_at_ms >= {EPOCH_MS_MIN}),
            PRIMARY KEY(task_id, output_index)
        ) STRICT, WITHOUT ROWID;
        CREATE INDEX IF NOT EXISTS idx_studio_follow_up_upscales_child
            ON studio_follow_up_upscales(child_task_id, task_id, output_index)
            WHERE child_task_id IS NOT NULL;
        CREATE TABLE IF NOT EXISTS studio_input_lineage (
            task_id TEXT NOT NULL REFERENCES unified_tasks(task_id) ON DELETE CASCADE,
            input_index INTEGER NOT NULL CHECK(input_index >= 0),
            source_task_id TEXT NOT NULL CHECK(length(source_task_id) > 0),
            source_output_index INTEGER NOT NULL CHECK(source_output_index >= 0),
            CHECK(task_id <> source_task_id),
            PRIMARY KEY(task_id, input_index)
        ) STRICT, WITHOUT ROWID;
        CREATE INDEX IF NOT EXISTS idx_studio_input_lineage_source
            ON studio_input_lineage(source_task_id, task_id);
        CREATE INDEX IF NOT EXISTS idx_unified_tasks_owner ON unified_tasks(owner_type, owner_id, status);
        CREATE INDEX IF NOT EXISTS idx_unified_tasks_type_status ON unified_tasks(task_type, status);
        CREATE INDEX IF NOT EXISTS idx_unified_tasks_cancellation ON unified_tasks(cancellation_id);
        CREATE INDEX IF NOT EXISTS idx_unified_tasks_status_updated ON unified_tasks(status, updated_at_ms DESC);
        CREATE INDEX IF NOT EXISTS idx_unified_tasks_recovery
            ON unified_tasks(updated_at_ms)
            WHERE orchestration_state IS NOT NULL
            AND status IN ({active_task_status_check});
        CREATE TABLE IF NOT EXISTS model_discovery_admissions (
            task_id TEXT NOT NULL REFERENCES unified_tasks(task_id) ON DELETE CASCADE,
            universal_id TEXT NOT NULL CHECK(length(universal_id) > 0),
            PRIMARY KEY(task_id, universal_id)
        ) WITHOUT ROWID, STRICT;
        CREATE TABLE IF NOT EXISTS private_image_asset_lookup (
            lookup_key TEXT NOT NULL,
            task_id TEXT NOT NULL REFERENCES unified_tasks(task_id) ON DELETE CASCADE,
            PRIMARY KEY(lookup_key, task_id)
        ) WITHOUT ROWID, STRICT;
        CREATE INDEX IF NOT EXISTS idx_private_image_asset_lookup_task
            ON private_image_asset_lookup(task_id);
        CREATE TRIGGER IF NOT EXISTS trg_private_image_asset_lookup_insert
        AFTER INSERT ON unified_tasks
        BEGIN
            {capture};
        END;
        CREATE TRIGGER IF NOT EXISTS trg_private_image_asset_lookup_update
        AFTER UPDATE OF task_type, metadata, orchestration_state, result ON unified_tasks
        WHEN NEW.task_type IS NOT OLD.task_type
            OR NEW.metadata IS NOT OLD.metadata
            OR NEW.orchestration_state IS NOT OLD.orchestration_state
            OR NEW.result IS NOT OLD.result
        BEGIN
            DELETE FROM private_image_asset_lookup
             WHERE task_id = OLD.task_id AND lookup_key NOT IN (
                SELECT lookup_key FROM ({current_keys})
             );
            {capture};
        END;
    """


def index_existing_private_image_assets() -> str:
    return _index_private_image_assets(
        "SELECT task_id, task_type, metadata, orchestration_state, result FROM unified_tasks"
    )


def _index_private_image_assets(records_query: str, *, ignore_existing: bool = False) -> str:
    conflict = " ON CONFLICT(lookup_key, task_id) DO NOTHING" if ignore_existing else ""
    keys = _private_image_asset_keys(records_query)
    return f"INSERT INTO private_image_asset_lookup (lookup_key, task_id) {keys}{conflict}"


def _private_image_asset_keys(records_query: str) -> str:
    image_task_types = build_sql_check_clause(
        (TASK_TYPE_IMAGE_GENERATION, TASK_TYPE_IMAGE_EDIT, TASK_TYPE_IMAGE_VARIATION)
    )
    return f"""
        WITH changed AS ({records_query}),
        records AS (
            SELECT task_id, metadata, orchestration_state, result FROM changed
             WHERE task_type IN ({image_task_types})
                OR json_type(metadata, '$.task_assets') IS NOT NULL
                OR json_type(metadata, '$.image_record_rejected') IS NOT NULL
                OR json_type(orchestration_state, '$.image_execution') IS NOT NULL
        ),
        documents(task_id, body) AS (
            SELECT task_id, metadata FROM records
            UNION ALL SELECT task_id, orchestration_state FROM records
            UNION ALL SELECT task_id, result FROM records
            UNION ALL
            SELECT records.task_id, CASE WHEN json_valid(retained.value) THEN retained.value END
              FROM records, json_each(records.result) AS retained
             WHERE json_extract(records.result, '$.type') = 'image_record_rejection'
               AND retained.key IN ('retained_metadata', 'retained_result')
               AND retained.type = 'text'
        ),
        entries(task_id, key, type, value) AS (
            SELECT documents.task_id, entry.key, entry.type, entry.value
              FROM documents, json_each(documents.body) AS section,
                   json_tree(CASE section.type WHEN 'object' THEN section.value END) AS entry
             WHERE section.key IN ('task_assets', 'image_execution')
        ),
        keys(lookup_key, task_id) AS (
            SELECT 'root:' || value, task_id FROM entries
             WHERE key = 'root_path' AND type = 'text'
            UNION ALL
            SELECT 'file:' || (identity -> '$.device') || ':' || (identity -> '$.inode'), task_id
              FROM (
                  SELECT task_id, CASE WHEN type = 'object' THEN value END AS identity
                    FROM entries WHERE key = 'file_identity'
              )
             WHERE json_type(identity, '$.device') = 'integer'
               AND json_type(identity, '$.inode') = 'integer'
        )
        SELECT DISTINCT lookup_key, task_id FROM keys WHERE 1
    """
