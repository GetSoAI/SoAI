"""SoAI - Studio creation deletion receipts, claims, evidence and tombstones [backend/database/schema_scripts/studio_deletions.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3

from core.studio.deletion import STUDIO_DELETION_ACTIVE_PHASES, StudioDeletionPhase
from core.validation.epoch import EPOCH_MS_MIN
from database.schema_scripts.unified_tasks import build_sql_check_clause
from database.sql.script import execute_sql_script

__all__ = ("apply_studio_deletions_schema", "studio_deletion_active_predicate")


def studio_deletion_active_predicate() -> str:
    return f"phase IN ({build_sql_check_clause(tuple(sorted(STUDIO_DELETION_ACTIVE_PHASES)))})"


def apply_studio_deletions_schema(connection: sqlite3.Connection) -> None:
    phases = build_sql_check_clause(tuple(phase.value for phase in StudioDeletionPhase))
    execute_sql_script(
        connection,
        f"""
        CREATE TABLE IF NOT EXISTS studio_deletion_requests (
            request_id TEXT PRIMARY KEY CHECK(length(request_id) = 36),
            user_id INTEGER NOT NULL,
            target_digest TEXT NOT NULL CHECK(length(target_digest) = 64),
            step INTEGER NOT NULL CHECK(step >= 0),
            created_at_ms INTEGER NOT NULL CHECK(created_at_ms >= {EPOCH_MS_MIN}),
            after_task_id TEXT CHECK(length(after_task_id) > 0),
            sweep_progressed INTEGER NOT NULL DEFAULT 0 CHECK(sweep_progressed IN (0, 1)),
            FOREIGN KEY(user_id) REFERENCES webui_users(id) ON DELETE CASCADE
        ) STRICT, WITHOUT ROWID;
        CREATE INDEX IF NOT EXISTS idx_studio_deletion_requests_user_created
            ON studio_deletion_requests(user_id, created_at_ms);
        CREATE TABLE IF NOT EXISTS studio_deletion_targets (
            request_id TEXT NOT NULL
                REFERENCES studio_deletion_requests(request_id) ON DELETE CASCADE,
            task_id TEXT NOT NULL CHECK(length(task_id) > 0),
            phase TEXT NOT NULL CHECK(phase IN ({phases})),
            error TEXT CHECK((phase = 'failed') = (error IS NOT NULL)
                AND (error IS NULL OR json_valid(error))),
            updated_at_ms INTEGER NOT NULL CHECK(updated_at_ms >= {EPOCH_MS_MIN}),
            PRIMARY KEY(request_id, task_id)
        ) STRICT, WITHOUT ROWID;
        CREATE UNIQUE INDEX IF NOT EXISTS idx_studio_deletion_targets_active_claim
            ON studio_deletion_targets(task_id) WHERE {studio_deletion_active_predicate()};
        CREATE INDEX IF NOT EXISTS idx_studio_deletion_targets_task
            ON studio_deletion_targets(task_id, updated_at_ms DESC);
        CREATE TABLE IF NOT EXISTS studio_deletion_evidence (
            task_id TEXT PRIMARY KEY CHECK(length(task_id) > 0),
            user_id INTEGER NOT NULL,
            inventory_after_index INTEGER NOT NULL DEFAULT -1 CHECK(inventory_after_index >= -1),
            inventory_ready INTEGER NOT NULL DEFAULT 0 CHECK(inventory_ready IN (0, 1)),
            attempt_started_at_ms INTEGER NOT NULL CHECK(attempt_started_at_ms >= {EPOCH_MS_MIN}),
            updated_at_ms INTEGER NOT NULL CHECK(updated_at_ms >= {EPOCH_MS_MIN})
        ) STRICT, WITHOUT ROWID;
        CREATE TABLE IF NOT EXISTS studio_deletion_entries (
            task_id TEXT NOT NULL REFERENCES studio_deletion_evidence(task_id) ON DELETE CASCADE,
            output_index INTEGER NOT NULL CHECK(output_index >= 0),
            record TEXT NOT NULL CHECK(json_valid(record) AND json_extract(record, '$.index') = output_index),
            state TEXT GENERATED ALWAYS AS (json_extract(record, '$.state')) VIRTUAL NOT NULL
                CHECK(state IN ('pending', 'moving', 'captured', 'removed', 'absent', 'retained')),
            capture_name TEXT GENERATED ALWAYS AS (json_extract(record, '$.capture_name')) VIRTUAL,
            PRIMARY KEY(task_id, output_index)
        ) STRICT, WITHOUT ROWID;
        CREATE INDEX IF NOT EXISTS idx_studio_deletion_entries_state
            ON studio_deletion_entries(task_id, state, output_index);
        CREATE INDEX IF NOT EXISTS idx_studio_deletion_entries_work
            ON studio_deletion_entries(task_id, output_index)
            WHERE state IN ('moving', 'captured');
        CREATE INDEX IF NOT EXISTS idx_studio_deletion_entries_in_flight
            ON studio_deletion_entries(task_id, output_index) WHERE capture_name IS NOT NULL;
        CREATE TABLE IF NOT EXISTS studio_deletion_invalidations (
            user_id INTEGER NOT NULL REFERENCES webui_users(id) ON DELETE CASCADE,
            task_id TEXT NOT NULL CHECK(length(task_id) > 0),
            after_task_id TEXT NOT NULL,
            PRIMARY KEY(user_id, task_id)
        ) STRICT, WITHOUT ROWID;
        CREATE TABLE IF NOT EXISTS studio_deletion_tombstones (
            user_id INTEGER NOT NULL,
            task_id TEXT NOT NULL CHECK(length(task_id) > 0),
            deleted_at_ms INTEGER NOT NULL CHECK(deleted_at_ms >= {EPOCH_MS_MIN}),
            PRIMARY KEY(user_id, task_id),
            FOREIGN KEY(user_id) REFERENCES webui_users(id) ON DELETE CASCADE
        ) STRICT, WITHOUT ROWID;
        """,
    )
