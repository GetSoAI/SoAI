"""SoAI - Persisted translation task authority [backend/database/repositories/tasks/translation_task_state.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from core.errors.exceptions import StateError
from core.serialization.json_parsing import parse_json_dict
from core.tasks.orchestration_context import OrchestrationContext
from core.tasks.status_policy import ACTIVE_TASK_STATUS_VALUES
from core.tasks.type_catalog import TASK_TYPE_TEXT_TRANSLATION
from core.translation.admission import TRANSLATION_MANIFEST_KEY
from core.translation.checkpoint import TranslationCheckpoint
from core.translation.execution_contract import validate_translation_checkpoint
from core.translation.manifest import TranslationManifest, translation_fingerprint
from database.core.query_execution import sync_fetch_one_as_dict
from database.core.sqlite_values import SQLiteRowDict

__all__ = (
    "PersistedTranslationTaskState",
    "decode_translation_task_state",
    "sync_translation_queue_replay_permitted",
    "translation_queue_replay_permitted",
)


@dataclass(frozen=True, slots=True)
class PersistedTranslationTaskState:
    manifest: TranslationManifest
    context: OrchestrationContext
    checkpoint: TranslationCheckpoint


def decode_translation_task_state(row: SQLiteRowDict) -> PersistedTranslationTaskState | None:
    if row.get("task_type") != TASK_TYPE_TEXT_TRANSLATION:
        return None
    raw_metadata = row.get("metadata")
    raw_state = row.get("orchestration_state")
    if not isinstance(raw_metadata, str) or not isinstance(raw_state, str):
        raise StateError("Translation work requires its accepted manifest and checkpoint.")
    metadata = parse_json_dict(raw_metadata, reject_duplicate_keys=True)
    manifest = TranslationManifest.from_dict(metadata.get(TRANSLATION_MANIFEST_KEY))
    context = OrchestrationContext.from_persisted_dict(
        parse_json_dict(raw_state, reject_duplicate_keys=True)
    )
    checkpoint = context.translation_checkpoint
    fingerprint = translation_fingerprint(manifest.to_dict())
    if (
        checkpoint is None
        or checkpoint.manifest_fingerprint != fingerprint
        or checkpoint.batch_index >= len(manifest.batches)
        or context.execution_universal_ids != (manifest.binding.universal_id,)
    ):
        raise StateError("Translation work has inconsistent accepted execution evidence.")
    validate_translation_checkpoint(manifest, checkpoint, manifest_fingerprint=fingerprint)
    return PersistedTranslationTaskState(
        manifest,
        context,
        checkpoint,
    )


def translation_queue_replay_permitted(
    row: SQLiteRowDict, owned: PersistedTranslationTaskState, now_ms: int
) -> bool:
    return (
        row.get("status") in ACTIVE_TASK_STATUS_VALUES
        and row.get("cancellation_requested_at_ms") is None
        and owned.checkpoint.observed_at_ms <= now_ms
        and owned.checkpoint.can_replay
    )


def sync_translation_queue_replay_permitted(
    connection: sqlite3.Connection, task_id: str, *, now_ms: int
) -> bool:
    cursor = connection.execute(
        "SELECT * FROM unified_tasks WHERE task_id = ? AND task_type = ?",
        (task_id, TASK_TYPE_TEXT_TRANSLATION),
    )
    cursor.row_factory = sqlite3.Row
    row = sync_fetch_one_as_dict(cursor)
    if row is None:
        return True
    if row.get("status") not in ACTIVE_TASK_STATUS_VALUES:
        return False
    owned = decode_translation_task_state(row)
    if owned is None:
        raise StateError("Translation queue lost its accepted operation.")
    return translation_queue_replay_permitted(row, owned, now_ms)
