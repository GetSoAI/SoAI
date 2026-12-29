"""SoAI - Studio search and follow-up visibility projection [backend/database/schema_scripts/studio_history_search.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3

from core.studio.history_search import fold_studio_search
from core.studio.image_artifacts import ImageArtifactAvailability, ImagePublicationState
from database.schema_scripts.unified_tasks import studio_history_scope_sql
from database.sql.script import execute_sql_script

__all__ = ("apply_studio_history_search_schema", "backfill_studio_history_search")

_SEARCH_FIELDS = (
    ("model", "$.studio_history.model"),
    ("prompt", "$.studio_history.prompt"),
    ("translation", "$.studio_history.translation"),
)
_REJECTED = "$.image_record_rejected"
_OPERATION = "$.studio_history.operation"
_HISTORY = "$.studio_history"
_OUTPUT_COUNT = "$.studio_history.requested_outputs"
_UPSCALE_OUTPUT = "$.image_execution.outcomes[0]"

_FTS_FIELDS = ("owner_key", "title", "task_key", "model", "prompt", "translation", "operation_key")


def _operation_sql(task: str) -> str:
    return f"""CASE WHEN json_type({task}.metadata, '{_OPERATION}') = 'text'
        THEN {task}.metadata ->> '{_OPERATION}' END"""


def _member(task: str) -> str:
    return f"json_type({task}.metadata, '$.studio_submission') = 'object'"


def _metadata_changed(path: str) -> str:
    return f"(old.metadata -> '{path}') IS NOT (new.metadata -> '{path}')"


def _folded_value(task: str, path: str) -> str:
    return f"""studio_fold(CASE WHEN {task}.metadata -> '{_REJECTED}' IS NULL
        AND json_type({task}.metadata, '{path}') = 'text'
        THEN {task}.metadata ->> '{path}' END)"""


def _usable_follow_up_child(child: str) -> str:
    return f"""CASE WHEN {child}.status = 'completed'
        AND {child}.metadata -> '{_REJECTED}' IS NULL
        AND {child}.result ->> '{_UPSCALE_OUTPUT}.type' = 'produced'
        AND {child}.result ->> '{_UPSCALE_OUTPUT}.publication' = '{ImagePublicationState.SAVED}'
        AND json_type({child}.result, '{_UPSCALE_OUTPUT}.receipt') = 'object'
        AND {child}.result ->> '{_UPSCALE_OUTPUT}.availability'
            IN ('{ImageArtifactAvailability.AVAILABLE}', '{ImageArtifactAvailability.UNVERIFIED}')
        THEN 1 ELSE 0 END"""


def _projection_insert(task: str, *, entering: bool = False) -> str:
    fields = ", ".join(_folded_value(task, path) for _, path in _SEARCH_FIELDS)
    source = "" if task == "new" else f" FROM unified_tasks AS {task}"
    predicate = _member(task)
    if entering:
        predicate += f" AND NOT coalesce({_member('old')}, 0)"
    return f"""
        INSERT INTO studio_history_search(
            creation_id, account_user_id, created_sort_ms, owner_key, title, task_key,
            model, prompt, translation, scope, operation, requested_outputs, usable_follow_ups
        )
        SELECT {task}.task_id, {task}.user_id, {task}.created_at_ms,
               printf('u%du', {task}.user_id), studio_fold({task}.studio_title),
               studio_fold({task}.task_id), {fields}, {_scope_sql(task)}, {_operation_sql(task)},
               coalesce(json_extract({task}.metadata, '{_OUTPUT_COUNT}'), 1),
               (SELECT count(*) FROM studio_follow_up_upscales AS follow
                JOIN unified_tasks AS child ON child.task_id = follow.child_task_id
                WHERE follow.task_id = {task}.task_id AND follow.state = 'admitted'
                  AND {_usable_follow_up_child("child")})
        {source} WHERE {predicate}
    """


def _projection_update() -> str:
    fields = ", ".join(
        f"""{column} = CASE WHEN {_metadata_changed(path)} OR {_metadata_changed(_REJECTED)}
             THEN {_folded_value("new", path)} ELSE {column} END"""
        for column, path in _SEARCH_FIELDS
    )
    return f"""
        UPDATE studio_history_search SET
            account_user_id = new.user_id, created_sort_ms = new.created_at_ms,
            owner_key = printf('u%du', new.user_id),
            title = CASE WHEN old.studio_title IS NOT new.studio_title
                    THEN studio_fold(new.studio_title) ELSE title END,
            scope = {_scope_sql("new")}, operation = {_operation_sql("new")},
            requested_outputs = coalesce(json_extract(new.metadata, '{_OUTPUT_COUNT}'), 1),
            {fields}
        WHERE creation_id = old.task_id AND {_member("new")}
    """


def _scope_sql(task: str) -> str:
    return studio_history_scope_sql(f"{task}.metadata")


def _linked_child_delta(child: str, delta: str) -> str:
    return f"""
        UPDATE studio_history_search
        SET usable_follow_ups = usable_follow_ups + ({delta}) * (
            SELECT count(*) FROM studio_follow_up_upscales AS follow
            WHERE follow.child_task_id = {child}.task_id AND follow.state = 'admitted'
              AND follow.task_id = studio_history_search.creation_id
        )
        WHERE creation_id IN (
            SELECT follow.task_id FROM studio_follow_up_upscales AS follow
            WHERE follow.child_task_id = {child}.task_id AND follow.state = 'admitted'
        )
    """


def _link_delta(link: str, delta: int) -> str:
    return f"""
        UPDATE studio_history_search
        SET usable_follow_ups = usable_follow_ups + {delta}
        WHERE creation_id = {link}.task_id AND {link}.state = 'admitted'
          AND EXISTS (SELECT 1 FROM unified_tasks AS child
                      WHERE child.task_id = {link}.child_task_id AND {_usable_follow_up_child("child")})
    """


def _fts_values(record: str) -> str:
    return ", ".join(f"{record}.{field}" for field in _FTS_FIELDS)


def _schema_sql() -> str:
    fts_columns = ", ".join(_FTS_FIELDS)
    change_guard = " OR ".join(f"old.{field} IS NOT new.{field}" for field in _FTS_FIELDS)
    metadata_guard = f"{_metadata_changed(_HISTORY)} OR {_metadata_changed(_REJECTED)}"
    old_usable = _usable_follow_up_child("old")
    new_usable = _usable_follow_up_child("new")
    return f"""
        CREATE TABLE IF NOT EXISTS studio_history_search (
            search_id INTEGER PRIMARY KEY,
            creation_id TEXT NOT NULL UNIQUE REFERENCES unified_tasks(task_id) ON DELETE CASCADE,
            account_user_id INTEGER NOT NULL,
            created_sort_ms INTEGER NOT NULL,
            owner_key TEXT NOT NULL,
            title TEXT NOT NULL,
            task_key TEXT NOT NULL,
            model TEXT NOT NULL,
            prompt TEXT NOT NULL,
            translation TEXT NOT NULL,
            scope TEXT,
            operation TEXT,
            operation_key TEXT GENERATED ALWAYS AS (replace(coalesce(operation, ''), '_', ' ')) VIRTUAL,
            requested_outputs ANY NOT NULL,
            usable_follow_ups INTEGER NOT NULL CHECK(usable_follow_ups >= 0),
            superseded INTEGER GENERATED ALWAYS AS (requested_outputs = usable_follow_ups) STORED
        ) STRICT;
        CREATE INDEX IF NOT EXISTS idx_studio_history_search_account
            ON studio_history_search(account_user_id, scope, created_sort_ms DESC, creation_id DESC);
        CREATE INDEX IF NOT EXISTS idx_studio_history_search_visible
            ON studio_history_search(account_user_id, scope, created_sort_ms DESC, creation_id DESC)
            WHERE superseded = 0;
        CREATE VIRTUAL TABLE IF NOT EXISTS studio_history_search_fts
            USING fts5({fts_columns}, content='studio_history_search',
                       content_rowid='search_id', tokenize='trigram case_sensitive 1');
        CREATE TRIGGER IF NOT EXISTS trg_studio_history_search_fts_insert
        AFTER INSERT ON studio_history_search BEGIN
            INSERT INTO studio_history_search_fts(rowid, {fts_columns})
            VALUES (new.search_id, {_fts_values("new")});
        END;
        CREATE TRIGGER IF NOT EXISTS trg_studio_history_search_fts_update
        AFTER UPDATE ON studio_history_search WHEN {change_guard} BEGIN
            INSERT INTO studio_history_search_fts(studio_history_search_fts, rowid, {fts_columns})
            VALUES ('delete', old.search_id, {_fts_values("old")});
            INSERT INTO studio_history_search_fts(rowid, {fts_columns})
            VALUES (new.search_id, {_fts_values("new")});
        END;
        CREATE TRIGGER IF NOT EXISTS trg_studio_history_search_fts_delete
        AFTER DELETE ON studio_history_search BEGIN
            INSERT INTO studio_history_search_fts(studio_history_search_fts, rowid, {fts_columns})
            VALUES ('delete', old.search_id, {_fts_values("old")});
        END;
        CREATE TRIGGER IF NOT EXISTS trg_unified_tasks_studio_history_insert
        AFTER INSERT ON unified_tasks WHEN {_member("new")} BEGIN
            {_projection_insert("new")};
        END;
        CREATE TRIGGER IF NOT EXISTS trg_unified_tasks_studio_history_update
        AFTER UPDATE OF metadata, studio_title, user_id, created_at_ms ON unified_tasks
        WHEN ({_member("old")}) IS NOT ({_member("new")})
             OR (old.metadata IS NOT new.metadata AND ({metadata_guard}))
             OR old.studio_title IS NOT new.studio_title
             OR old.user_id IS NOT new.user_id OR old.created_at_ms IS NOT new.created_at_ms
        BEGIN
            DELETE FROM studio_history_search
              WHERE creation_id = old.task_id AND NOT coalesce({_member("new")}, 0);
            {_projection_update()};
            {_projection_insert("new", entering=True)};
        END;
        CREATE TRIGGER IF NOT EXISTS trg_unified_tasks_studio_history_child_insert
        AFTER INSERT ON unified_tasks WHEN {new_usable} BEGIN
            {_linked_child_delta("new", "1")};
        END;
        CREATE TRIGGER IF NOT EXISTS trg_unified_tasks_studio_history_child_update
        AFTER UPDATE OF status, result, metadata ON unified_tasks
        WHEN (old.status IS NOT new.status OR old.result IS NOT new.result OR ({_metadata_changed(_REJECTED)}))
             AND EXISTS (SELECT 1 FROM studio_follow_up_upscales
                         WHERE child_task_id = new.task_id AND state = 'admitted')
             AND ({old_usable}) != ({new_usable})
        BEGIN
            {_linked_child_delta("new", f"CASE WHEN {new_usable} THEN 1 ELSE -1 END")};
        END;
        CREATE TRIGGER IF NOT EXISTS trg_unified_tasks_studio_history_child_deleted
        BEFORE DELETE ON unified_tasks WHEN {old_usable} BEGIN
            {_linked_child_delta("old", "-1")};
        END;
        CREATE TRIGGER IF NOT EXISTS trg_studio_follow_up_history_insert
        AFTER INSERT ON studio_follow_up_upscales BEGIN
            {_link_delta("new", 1)};
        END;
        CREATE TRIGGER IF NOT EXISTS trg_studio_follow_up_history_update
        AFTER UPDATE OF state, child_task_id ON studio_follow_up_upscales
        WHEN old.state IS NOT new.state OR old.child_task_id IS NOT new.child_task_id BEGIN
            {_link_delta("old", -1)};
            {_link_delta("new", 1)};
        END;
        CREATE TRIGGER IF NOT EXISTS trg_studio_follow_up_history_delete
        AFTER DELETE ON studio_follow_up_upscales BEGIN
            {_link_delta("old", -1)};
        END;
    """


def apply_studio_history_search_schema(connection: sqlite3.Connection) -> None:
    connection.create_function("studio_fold", 1, fold_studio_search, deterministic=True)
    execute_sql_script(connection, _schema_sql())


def backfill_studio_history_search(connection: sqlite3.Connection) -> None:
    connection.execute(_projection_insert("task"))
