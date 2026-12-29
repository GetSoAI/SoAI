"""SoAI - Replay-safe durable translation acceptance [backend/database/repositories/tasks/translation_admission.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3
from functools import partial
from typing import TYPE_CHECKING

import aiosqlite

from core.errors.exceptions import (
    ConflictError,
    NotFoundError,
    SoAIError,
    StateError,
)
from core.mutations.identity_window import validate_mutation_identity_window
from core.runtime.shutdown_errors import SERVER_SHUTTING_DOWN_MESSAGE, ServerShuttingDownError
from core.serialization.json_parsing import parse_json_dict
from core.tasks.enums import TaskStatus
from core.tasks.type_catalog import TASK_TYPE_TEXT_TRANSLATION
from core.timing.epoch import epoch_ms
from core.translation.admission import (
    TRANSLATION_MANIFEST_KEY,
    TRANSLATION_SUBMISSION_KEY,
    TranslationAdmission,
    TranslationReceipt,
    TranslationSubmission,
)
from core.translation.contracts import MAX_RESULT_STORAGE_BYTES, TRANSLATION_TTL_MS, utf8_size
from core.translation.lifecycle import TranslationFinalizationClaim
from core.translation.manifest import TranslationManifest
from core.translation.request_errors import build_translation_request_error
from core.translation.results import validate_owned_translation_result
from core.types.json import JSONDict
from database.core.query_execution import query_one_to_dict, sync_fetch_one_as_dict
from database.core.read_transaction import run_read_transaction
from database.core.savepoints import SQLiteSavepoint
from database.repositories.tasks.account_access import read_human_account_policy
from database.repositories.tasks.crud import sync_create_unified_task
from database.repositories.tasks.finalization import sync_finalize_unified_task
from database.repositories.tasks.mutation_admission_clock import advance_mutation_admission_clock
from database.repositories.tasks.orchestrator_queue_acceptance import (
    durable_acceptance_disk_failure,
    enforce_durable_queue_hard_limit,
    insert_durable_inference_task,
)
from database.repositories.tasks.translation_account_access import (
    require_translation_account_access,
    require_translation_account_policy,
)
from database.repositories.tasks.translation_workspace import claim_translation_workspace

if TYPE_CHECKING:
    from database.core.sqlite_values import SQLiteRowDict
    from database.repositories.tasks.durable_acceptance_policy import DurableAcceptancePolicy
    from database.repositories.tasks.internal_protocols import DatabaseTaskAdmissionOwnerProtocol

__all__ = (
    "accept_translation",
    "lookup_translation_submission",
    "read_owned_translation",
    "sync_accept_translation",
    "sync_lookup_translation_submission",
    "query_owned_translation",
)


_SUBMISSION_SQL = """
    SELECT user_id, task_type, metadata, completed_at_ms, updated_at_ms, ttl_ms FROM unified_tasks WHERE task_id = ?
"""


def _metadata(row: SQLiteRowDict) -> JSONDict:
    value = row.get("metadata")
    if not isinstance(value, str):
        raise StateError("Translation task has no accepted metadata.")
    return parse_json_dict(value, reject_duplicate_keys=True)


def _replay(
    row: SQLiteRowDict, user_id: int, submission: TranslationSubmission
) -> TranslationReceipt:
    if row.get("user_id") != user_id or row.get("task_type") != TASK_TYPE_TEXT_TRANSLATION:
        raise StateError("The accepted task does not match the translation identity.")
    completed_at = row.get("completed_at_ms")
    if isinstance(completed_at, int) and epoch_ms() > completed_at + TRANSLATION_TTL_MS:
        raise build_translation_request_error(
            NotFoundError("This translation expired. Submit a new request if needed.")
        )
    accepted = TranslationSubmission.from_dict(_metadata(row).get(TRANSLATION_SUBMISSION_KEY))
    if accepted.request_id != submission.request_id:
        raise StateError("The accepted task has a different translation identity.")
    if accepted.fingerprint != submission.fingerprint:
        raise build_translation_request_error(
            ConflictError(
                "This translation request identity already belongs to a different request. Submit the changed text with a new request identity."
            )
        )
    return TranslationReceipt(submission.task_id(user_id), False)


def sync_lookup_translation_submission(
    connection: sqlite3.Connection, user_id: int, submission: TranslationSubmission
) -> TranslationReceipt | None:
    require_translation_account_access(connection, user_id)
    row = sync_fetch_one_as_dict(
        connection.execute(_SUBMISSION_SQL, (submission.task_id(user_id),))
    )
    return _replay(row, user_id, submission) if row is not None else None


def sync_accept_translation(
    connection: sqlite3.Connection,
    admission: TranslationAdmission,
    policy: DurableAcceptancePolicy,
    preflight_failure: SoAIError | None,
) -> TranslationReceipt:
    submission = admission.submission
    task_id = submission.task_id(admission.user_id)
    with SQLiteSavepoint(connection, "accept_translation"):
        require_translation_account_access(connection, admission.user_id)
        existing = sync_fetch_one_as_dict(connection.execute(_SUBMISSION_SQL, (task_id,)))
        if existing is not None:
            return _replay(existing, admission.user_id, submission)
        validate_mutation_identity_window(
            submission.request_id, advance_mutation_admission_clock(connection, epoch_ms())
        )
        if (
            admission.authority.shutdown_event.is_set()
            or admission.authority.quiescent_event.is_set()
        ):
            raise ServerShuttingDownError(SERVER_SHUTTING_DOWN_MESSAGE)
        if admission.authority.runtime_id != submission.runtime_id:
            raise build_translation_request_error(
                ConflictError(
                    "The translation context is stale. Refresh the context before submitting."
                )
            )
        if preflight_failure is not None:
            raise preflight_failure
        task = admission.task
        if (
            task is None
            or task.task_id != task_id
            or task.task_type != TASK_TYPE_TEXT_TRANSLATION
            or task.ttl_ms != TRANSLATION_TTL_MS
            or task.user_id != admission.user_id
        ):
            raise StateError("Translation admission task identity is invalid.")
        metadata = parse_json_dict(task.metadata or "", reject_duplicate_keys=True)
        if TranslationSubmission.from_dict(metadata.get(TRANSLATION_SUBMISSION_KEY)) != submission:
            raise StateError("Translation task metadata has a different submission identity.")
        if admission.workspace is not None:
            claim_translation_workspace(connection, admission.user_id, task_id, admission.workspace)
        if admission.inference is None:
            manifest = TranslationManifest.from_dict(metadata.get(TRANSLATION_MANIFEST_KEY))
            if manifest.batches or not sync_create_unified_task(connection, task):
                raise StateError("Translation without inference could not be accepted.")
            finalization = sync_finalize_unified_task(
                connection,
                (),
                task_id,
                TaskStatus.COMPLETED.value,
                translation_finalization=TranslationFinalizationClaim(None, None),
            )
            if not finalization.updated:
                raise StateError("Translation without inference could not be completed.")
        else:
            if (
                admission.inference.task != task
                or admission.inference.queue_item.task_id != task_id
            ):
                raise StateError("Translation queue item has a different task identity.")
            enforce_durable_queue_hard_limit(connection, policy.durable_queue_hard_limit_tasks)
            insert_durable_inference_task(connection, admission.inference)
        return TranslationReceipt(task_id, True)


async def lookup_translation_submission(
    self: DatabaseTaskAdmissionOwnerProtocol, user_id: int, submission: TranslationSubmission
) -> TranslationReceipt | None:
    return await self.core.writer.queue_write_operation(
        sync_lookup_translation_submission, user_id, submission
    )


async def accept_translation(
    self: DatabaseTaskAdmissionOwnerProtocol,
    admission: TranslationAdmission,
    *,
    preflight_failure: SoAIError | None = None,
) -> TranslationReceipt:
    policy = self.durable_acceptance_policy
    if preflight_failure is None:
        preflight_failure = await durable_acceptance_disk_failure(
            policy, operation="database.tasks.translation_disk_admission"
        )
    return await self.core.writer.queue_write_operation(
        sync_accept_translation,
        admission,
        policy,
        preflight_failure,
        enqueue_timeout=policy.acceptance_db_busy_timeout_sec,
        retain_resources_until_complete=True,
    )


async def query_owned_translation(
    connection: aiosqlite.Connection, *, user_id: int, task_id: str
) -> tuple[JSONDict, TranslationManifest | None]:
    require_translation_account_policy(*await read_human_account_policy(connection, user_id))
    row = await query_one_to_dict(
        connection,
        "SELECT * FROM unified_tasks WHERE task_id = ? AND task_type = ? AND user_id = ?",
        (task_id, TASK_TYPE_TEXT_TRANSLATION, user_id),
    )
    if row is None:
        raise NotFoundError("This translation is unavailable. Submit a new request if needed.")
    timestamp = row.get("completed_at_ms") or row.get("updated_at_ms")
    if not isinstance(timestamp, int) or (
        row.get("completed_at_ms") is not None and epoch_ms() > timestamp + TRANSLATION_TTL_MS
    ):
        raise NotFoundError("This translation is unavailable. Submit a new request if needed.")
    metadata = _metadata(row)
    rejected = metadata.get("translation_record_rejected") is True
    manifest = (
        None if rejected else TranslationManifest.from_dict(metadata.get(TRANSLATION_MANIFEST_KEY))
    )
    raw_result = row.get("result")
    result = None
    if isinstance(raw_result, str) and manifest is not None:
        if (
            len(raw_result) > MAX_RESULT_STORAGE_BYTES
            or utf8_size(raw_result, field="Retained translation result") > MAX_RESULT_STORAGE_BYTES
        ):
            raise StateError("The retained translation result exceeds its size limit.")
        raw_status = row.get("status")
        if not isinstance(raw_status, str) or not TaskStatus(raw_status).is_terminal():
            raise StateError("An active translation cannot expose an uncommitted result.")
        result = validate_owned_translation_result(
            manifest,
            parse_json_dict(raw_result, reject_duplicate_keys=True),
            TaskStatus(raw_status),
        )
    projection: JSONDict = {
        "task_id": task_id,
        "status": row.get("status"),
        "binding": (
            {"model": manifest.binding.universal_id, "provider": manifest.binding.provider_id}
            if manifest is not None
            else None
        ),
        "result": result,
        "cause": row.get("public_error_message"),
        "expires_at_ms": (
            timestamp + TRANSLATION_TTL_MS if row.get("completed_at_ms") is not None else None
        ),
    }
    return projection, manifest


async def read_owned_translation(
    self: DatabaseTaskAdmissionOwnerProtocol, user_id: int, task_id: str
) -> JSONDict:
    projection, _manifest = await self.core.reader.execute_read(
        run_read_transaction, partial(query_owned_translation, user_id=user_id, task_id=task_id)
    )
    return projection
