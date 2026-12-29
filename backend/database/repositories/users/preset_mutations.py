"""SoAI - Transactional preset mutation state machines [backend/database/repositories/users/preset_mutations.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3
from typing import TYPE_CHECKING

from core.errors.exceptions import StateError
from core.presets.identity import PRESET_LIMIT_PER_USER, canonicalize_preset_name, preset_name_key
from core.presets.stored_projection import PresetStoredIntegrityError
from core.runtime.soai_identifiers import create_prefixed_hex_id
from core.timing.epoch import epoch_ms
from core.types.json import JSONDict
from core.validation.epoch import EPOCH_MS_MAX, EPOCH_MS_MIN
from core.validation.integers import is_positive_strict_int
from core.validation.javascript_integer import JAVASCRIPT_SAFE_INTEGER_MAX
from database.repositories.event_outbox.library_changes import sync_enqueue_library_changed
from database.repositories.users.preset_rows import project_preset_row, read_owned_preset_row

if TYPE_CHECKING:
    from core.presets.catalog import PresetCatalog
    from core.presets.contracts import (
        PresetMutationResult,
        PresetMutationStatus,
        PresetProjectedRecord,
    )

__all__ = (
    "sync_create_preset",
    "sync_delete_preset",
    "sync_rename_preset",
    "sync_replace_preset",
    "sync_reset_presets",
)

_ID_INSERT_ATTEMPTS = 3
_NAME_UNIQUE_ERROR = (
    "UNIQUE constraint failed: "
    "webui_presets.user_id, webui_presets.scope, webui_presets.name_key"
)
_ID_UNIQUE_ERROR = "UNIQUE constraint failed: webui_presets.id"


def _result(
    status: PresetMutationStatus,
    preset: PresetProjectedRecord | None = None,
) -> PresetMutationResult:
    return {"status": status, "preset": preset}


def _created_timestamp() -> int:
    timestamp = int(epoch_ms())
    if timestamp < EPOCH_MS_MIN or timestamp > EPOCH_MS_MAX:
        raise StateError("Current time is outside the supported preset range.")
    return timestamp


def _project_success(row: JSONDict | None, catalog: PresetCatalog) -> PresetMutationResult:
    if row is None:
        raise StateError("Preset mutation did not return its committed row.")
    try:
        projected = project_preset_row(row, catalog)
    except PresetStoredIntegrityError as exception:
        raise StateError("Preset mutation produced an invalid row.") from exception
    return _result("success", projected)


def _is_integrity_error(exception: sqlite3.IntegrityError, expected: str) -> bool:
    return str(exception) == expected


def sync_create_preset(
    conn: sqlite3.Connection,
    catalog: PresetCatalog,
    user_id: int,
    name: str,
    sections_json: str,
) -> PresetMutationResult:
    canonical_name = canonicalize_preset_name(name)
    name_key = preset_name_key(canonical_name)
    owner = conn.execute(
        "SELECT 1 FROM webui_users WHERE id = ? AND account_type = 'human'",
        (user_id,),
    ).fetchone()
    if owner is None:
        return _result("not_found")
    conflict = conn.execute(
        "SELECT 1 FROM webui_presets WHERE user_id = ? AND scope = ? AND name_key = ?",
        (user_id, catalog.scope, name_key),
    ).fetchone()
    if conflict is not None:
        return _result("name_conflict")
    count_row = conn.execute(
        "SELECT count(*) FROM webui_presets WHERE user_id = ? AND scope = ?",
        (user_id, catalog.scope),
    ).fetchone()
    if count_row is None:
        raise StateError("Preset capacity query returned no row.")
    if int(count_row[0]) >= PRESET_LIMIT_PER_USER:
        return _result("limit_reached")
    timestamp = _created_timestamp()
    for _attempt in range(_ID_INSERT_ATTEMPTS):
        preset_id = create_prefixed_hex_id("preset")
        try:
            conn.execute(
                """
                INSERT INTO webui_presets (
                    id, user_id, scope, name, name_key, sections_json, revision,
                    created_at_ms, modified_at_ms
                ) VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?)
                """,
                (
                    preset_id,
                    user_id,
                    catalog.scope,
                    canonical_name,
                    name_key,
                    sections_json,
                    timestamp,
                    timestamp,
                ),
            )
        except sqlite3.IntegrityError as exception:
            if _is_integrity_error(exception, _ID_UNIQUE_ERROR):
                continue
            if _is_integrity_error(exception, _NAME_UNIQUE_ERROR):
                return _result("name_conflict")
            raise
        sync_enqueue_library_changed(conn, user_id, catalog.library_event_type)
        return _project_success(
            read_owned_preset_row(conn, catalog, user_id=user_id, preset_id=preset_id),
            catalog,
        )
    raise StateError("Preset identifier allocation failed after three attempts.")


def _next_version(row: JSONDict) -> tuple[int, int] | None:
    revision = row.get("revision")
    modified_at_ms = row.get("modified_at_ms")
    if (
        not is_positive_strict_int(revision)
        or revision >= JAVASCRIPT_SAFE_INTEGER_MAX
        or not is_positive_strict_int(modified_at_ms)
        or modified_at_ms >= EPOCH_MS_MAX
    ):
        return None
    current_time = int(epoch_ms())
    next_modified_at_ms = max(current_time, modified_at_ms + 1)
    if next_modified_at_ms > EPOCH_MS_MAX:
        return None
    return revision + 1, next_modified_at_ms


def _sync_update_preset(
    conn: sqlite3.Connection,
    catalog: PresetCatalog,
    *,
    user_id: int,
    preset_id: str,
    expected_revision: int,
    name: str,
    replacement_sections_json: str | None,
) -> PresetMutationResult:
    row = read_owned_preset_row(conn, catalog, user_id=user_id, preset_id=preset_id)
    if row is None:
        return _result("not_found")
    try:
        project_preset_row(row, catalog)
    except PresetStoredIntegrityError:
        return _result("corrupt_record")
    stored_revision = row["revision"]
    if stored_revision != expected_revision:
        return _result("revision_conflict")
    canonical_name = canonicalize_preset_name(name)
    name_key = preset_name_key(canonical_name)
    sections_json = (
        replacement_sections_json if replacement_sections_json is not None else row["sections_json"]
    )
    if (
        row["name"] == canonical_name
        and row["name_key"] == name_key
        and row["sections_json"] == sections_json
    ):
        return _project_success(row, catalog)
    next_version = _next_version(row)
    if next_version is None:
        return _result("revision_exhausted")
    next_revision, modified_at_ms = next_version
    try:
        conn.execute(
            """
            UPDATE webui_presets
            SET name = ?, name_key = ?, sections_json = ?, revision = ?, modified_at_ms = ?
            WHERE id = ? AND user_id = ? AND scope = ?
            """,
            (
                canonical_name,
                name_key,
                sections_json,
                next_revision,
                modified_at_ms,
                preset_id,
                user_id,
                catalog.scope,
            ),
        )
    except sqlite3.IntegrityError as exception:
        if _is_integrity_error(exception, _NAME_UNIQUE_ERROR):
            return _result("name_conflict")
        raise
    sync_enqueue_library_changed(conn, user_id, catalog.library_event_type)
    return _project_success(
        read_owned_preset_row(conn, catalog, user_id=user_id, preset_id=preset_id),
        catalog,
    )


def sync_rename_preset(
    conn: sqlite3.Connection,
    catalog: PresetCatalog,
    user_id: int,
    preset_id: str,
    expected_revision: int,
    name: str,
) -> PresetMutationResult:
    return _sync_update_preset(
        conn,
        catalog,
        user_id=user_id,
        preset_id=preset_id,
        expected_revision=expected_revision,
        name=name,
        replacement_sections_json=None,
    )


def sync_replace_preset(
    conn: sqlite3.Connection,
    catalog: PresetCatalog,
    user_id: int,
    preset_id: str,
    expected_revision: int,
    name: str,
    sections_json: str,
) -> PresetMutationResult:
    return _sync_update_preset(
        conn,
        catalog,
        user_id=user_id,
        preset_id=preset_id,
        expected_revision=expected_revision,
        name=name,
        replacement_sections_json=sections_json,
    )


def sync_delete_preset(
    conn: sqlite3.Connection,
    catalog: PresetCatalog,
    user_id: int,
    preset_id: str,
    expected_revision: int,
) -> PresetMutationResult:
    row = conn.execute(
        "SELECT revision FROM webui_presets WHERE id = ? AND user_id = ? AND scope = ?",
        (preset_id, user_id, catalog.scope),
    ).fetchone()
    if row is None:
        return _result("not_found")
    revision = row["revision"]
    if not is_positive_strict_int(revision) or revision > JAVASCRIPT_SAFE_INTEGER_MAX:
        return _result("corrupt_record")
    if revision != expected_revision:
        return _result("revision_conflict")
    conn.execute(
        "DELETE FROM webui_presets WHERE id = ? AND user_id = ? AND scope = ?",
        (preset_id, user_id, catalog.scope),
    )
    sync_enqueue_library_changed(conn, user_id, catalog.library_event_type)
    return _result("success")


def sync_reset_presets(conn: sqlite3.Connection, catalog: PresetCatalog, user_id: int) -> int:
    cursor = conn.execute(
        "DELETE FROM webui_presets WHERE user_id = ? AND scope = ?",
        (user_id, catalog.scope),
    )
    deleted = max(0, int(cursor.rowcount))
    if deleted:
        sync_enqueue_library_changed(conn, user_id, catalog.library_event_type)
    return deleted
