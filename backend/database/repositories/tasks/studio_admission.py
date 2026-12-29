"""SoAI - Replay-safe image task acceptance [backend/database/repositories/tasks/studio_admission.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3

import aiosqlite

from core.errors.exceptions import ConflictError, SoAIError, StateError, ValidationError
from core.errors.payload import ErrorPublicPayload
from core.errors.public_projection import apply_public_error_payload
from core.media.image_request_errors import build_image_request_validation_error
from core.runtime.shutdown_errors import SERVER_SHUTTING_DOWN_MESSAGE, ServerShuttingDownError
from core.serialization.json_parsing import parse_json_dict
from core.studio.accepted_parameters import require_accepted_image_parameters
from core.studio.account_access import (
    resolve_studio_account_access,
    studio_admission_requires_file_read,
)
from core.studio.image_execution import ImageExecutionPolicy, ImageExecutionSafety
from core.studio.image_recipe import ImageRecipeRecord
from core.studio.inference_admission import (
    StudioInferenceAdmissionRequest,
    StudioInferenceAdmissionResult,
)
from core.studio.input_assets import ImageTaskAssets
from core.studio.operation_deadline import ImageOperationDeadline
from core.studio.submission import (
    StudioSubmissionRecord,
)
from core.studio.tool_operations import image_tool_operation
from core.tasks.admission_authority import TaskAdmissionAuthority
from core.tasks.orchestration_context import OrchestrationContext
from core.tasks.type_catalog import TASK_TYPE_STUDIO_JOB
from core.timing.epoch import epoch_ms
from core.types.json import JSONDict, is_json_dict
from database.core.query_execution import query_one_to_dict, sync_fetch_one_as_dict
from database.core.read_transaction import run_read_transaction
from database.core.savepoints import SQLiteSavepoint
from database.core.sqlite_values import SQLiteRowDict
from database.repositories.tasks.account_access import read_human_account_policy
from database.repositories.tasks.durable_acceptance_policy import DurableAcceptancePolicy
from database.repositories.tasks.image_asset_ownership import (
    require_image_acceptance_open,
    require_unadopted_image_inputs,
)
from database.repositories.tasks.internal_protocols import DatabaseTaskAdmissionOwnerProtocol
from database.repositories.tasks.orchestrator_queue_acceptance import (
    durable_acceptance_disk_failure,
    enforce_durable_queue_hard_limit,
    insert_durable_inference_task,
)
from database.repositories.tasks.studio_account_access import require_studio_account_access
from database.repositories.tasks.studio_deletion_claims import (
    build_studio_creation_deleted_error,
    is_studio_task_tombstoned,
    sync_is_studio_task_tombstoned,
)
from database.repositories.tasks.studio_follow_ups import (
    sync_require_pending_studio_follow_up,
    sync_settle_studio_follow_up,
)
from database.repositories.tasks.studio_provenance import (
    sync_record_studio_input_lineage,
    sync_require_studio_recipe_source,
)
from database.repositories.users.conversation_ownership import ensure_conversation_owned
from database.repositories.users.domain_event_outbox_dispatch_signal import (
    notify_domain_event_outbox_dispatch_requested,
)

__all__ = ("lookup_studio_submission_query", "sync_accept_studio_inference_task")

_SUBMISSION_QUERY = "SELECT user_id, metadata FROM unified_tasks WHERE task_id = ?"


def _metadata(row: SQLiteRowDict) -> JSONDict:
    value = row.get("metadata")
    if not isinstance(value, str):
        raise StateError("Accepted image task is missing its immutable metadata.")
    return parse_json_dict(value, reject_duplicate_keys=True)


def _replay(
    row: SQLiteRowDict,
    metadata: JSONDict,
    user_id: int,
    submission: StudioSubmissionRecord,
) -> StudioInferenceAdmissionResult:
    accepted = StudioSubmissionRecord.from_dict(metadata.get("studio_submission"))
    if row.get("user_id") != user_id or accepted.request_id != submission.request_id:
        raise StateError("Studio submission identity is inconsistent with its task owner.")
    if accepted.fingerprint != submission.fingerprint:
        error = ConflictError("Studio submission fingerprint conflicts with its accepted identity.")
        apply_public_error_payload(
            error,
            ErrorPublicPayload(
                code=error.code,
                message=(
                    "This submission identity was already used for different settings. "
                    "Use a new submission identity to change the request."
                ),
                details={"reason": "submission_identity_conflict"},
                http_status=409,
            ),
        )
        raise error
    deadline = ImageOperationDeadline.from_dict(metadata.get("operation_deadline"))
    return StudioInferenceAdmissionResult(
        submission.task_id(user_id), False, deadline.accepted_at_ms
    )


async def lookup_studio_submission_query(
    connection: aiosqlite.Connection,
    user_id: int,
    submission: StudioSubmissionRecord,
) -> StudioInferenceAdmissionResult | None:
    async def lookup(snapshot: aiosqlite.Connection) -> StudioInferenceAdmissionResult | None:
        task_id = submission.task_id(user_id)
        row = await query_one_to_dict(snapshot, _SUBMISSION_QUERY, (task_id,))
        if row is None:
            if await is_studio_task_tombstoned(snapshot, user_id, task_id):
                raise build_studio_creation_deleted_error("request_id")
            return None
        metadata = _metadata(row)
        recipe = ImageRecipeRecord.from_dict(metadata.get("image_recipe"))
        user, policy = await read_human_account_policy(snapshot, user_id)
        resolve_studio_account_access(
            user, policy, read_inputs=studio_admission_requires_file_read(recipe.requested)
        )
        return _replay(row, metadata, user_id, submission)

    return await run_read_transaction(connection, lookup)


def sync_accept_studio_inference_task(
    connection: sqlite3.Connection,
    request: StudioInferenceAdmissionRequest,
    authority: TaskAdmissionAuthority,
    policy: DurableAcceptancePolicy,
    admission_failure: SoAIError | None,
) -> StudioInferenceAdmissionResult:
    inference = request.inference
    task = inference.task
    metadata = parse_json_dict(task.metadata, reject_duplicate_keys=True) if task.metadata else {}
    submission = StudioSubmissionRecord.from_dict(metadata.get("studio_submission"))
    recipe = ImageRecipeRecord.from_dict(metadata.get("image_recipe"))
    if recipe.submission_fingerprint != submission.fingerprint:
        raise ValidationError("Studio submission fingerprint differs from its requested recipe.")
    if metadata.get("studio_history") != recipe.history_fields():
        raise ValidationError("Studio history fields differ from the accepted image recipe.")
    task_id = submission.task_id(task.user_id)
    if task_id != task.task_id or task_id != inference.queue_item.task_id:
        raise ValidationError(
            "Studio task and durable queue identities must match their submission."
        )
    with SQLiteSavepoint(connection, "studio_inference_acceptance"):
        row = sync_fetch_one_as_dict(connection.execute(_SUBMISSION_QUERY, (task_id,)))
        accepted_metadata = _metadata(row) if row is not None else metadata
        accepted_recipe = (
            ImageRecipeRecord.from_dict(accepted_metadata.get("image_recipe"))
            if row is not None
            else recipe
        )
        user = require_studio_account_access(
            connection,
            task.user_id,
            read_inputs=studio_admission_requires_file_read(accepted_recipe.requested),
        )
        if row is not None:
            return _replay(row, accepted_metadata, task.user_id, submission)
        if sync_is_studio_task_tombstoned(connection, task.user_id, task_id):
            raise build_studio_creation_deleted_error("request_id")
        source = recipe.provenance.get("source_output") if recipe.provenance is not None else None
        follow_up = (
            sync_require_pending_studio_follow_up(connection, task.user_id, submission, source)
            if submission.namespace == "studio_follow_up"
            else None
        )
        if is_json_dict(source):
            sync_require_studio_recipe_source(connection, task.user_id, recipe.requested, source)
        origin = recipe.provenance.get("origin") if recipe.provenance is not None else None
        if is_json_dict(origin) and origin.get("type") == "chat":
            conversation_id = origin.get("conversation_id")
            storage_call_id = origin.get("storage_call_id")
            if not isinstance(conversation_id, str) or not isinstance(storage_call_id, str):
                raise ValidationError("Studio Chat origin requires canonical identities.")
            ensure_conversation_owned(connection, conversation_id, task.user_id)
            origin_row = connection.execute(
                "SELECT tool_name FROM webui_chat_tool_calls WHERE id = ? AND conv_id = ?",
                (storage_call_id, conversation_id),
            ).fetchone()
            if (
                origin_row is None
                or image_tool_operation(origin_row[0]) != recipe.requested.operation
            ):
                raise ValidationError("Studio Chat origin has no matching owned image tool call.")
        now = epoch_ms()
        submission.validate_new_identity(now)
        if authority.shutdown_event.is_set() or authority.quiescent_event.is_set():
            raise ServerShuttingDownError(SERVER_SHUTTING_DOWN_MESSAGE)
        submission.require_current_runtime(authority.runtime_id)
        if (
            user.get("identity_revision") != request.user_identity_revision
            or user.get("workspace_path") != request.workspace_path
        ):
            raise build_image_request_validation_error(
                "Your account or workspace changed while preparing this request. Refresh and select the inputs again.",
                reason="workspace_changed",
            )
        deadline = ImageOperationDeadline.from_dict(metadata.get("operation_deadline"))
        require_image_acceptance_open(
            deadline, request.admission_deadline, request.cancellation, now_ms=now
        )
        assets = _validate_new_image_task(request, authority, metadata, recipe, deadline)
        require_unadopted_image_inputs(connection, assets, deadline, request.admission_deadline)
        enforce_durable_queue_hard_limit(connection, policy.durable_queue_hard_limit_tasks)
        if admission_failure is not None:
            raise admission_failure
        insert_durable_inference_task(connection, inference)
        if is_json_dict(source):
            sync_record_studio_input_lineage(connection, task_id, 0, source)
        if follow_up is not None and not sync_settle_studio_follow_up(
            connection, *follow_up, "admitted", task_id, None
        ):
            raise StateError("Studio follow-up could not link its accepted child.")
        require_image_acceptance_open(
            deadline, request.admission_deadline, request.cancellation, now_ms=epoch_ms()
        )
        return StudioInferenceAdmissionResult(
            task_id, True, deadline.accepted_at_ms, follow_up_linked=follow_up is not None
        )


def _validate_new_image_task(
    request: StudioInferenceAdmissionRequest,
    authority: TaskAdmissionAuthority,
    metadata: JSONDict,
    recipe: ImageRecipeRecord,
    deadline: ImageOperationDeadline,
) -> ImageTaskAssets:
    inference = request.inference
    task = inference.task
    if (
        task.task_type != TASK_TYPE_STUDIO_JOB
        or task.ttl_ms is not None
        or task.max_concurrent is not None
        or task.status != "queued"
    ):
        raise ValidationError(
            "Studio admission requires retained history and ordinary owner limits."
        )
    queue_item = inference.queue_item
    if (
        queue_item.phase != "ready"
        or queue_item.lease_owner is not None
        or queue_item.lease_expires_at_ms is not None
        or queue_item.attempt_count != 0
    ):
        raise ValidationError("New Studio work requires an unclaimed durable queue item.")
    if queue_item.dedup_hash is not None or queue_item.dedup_lead_task_id is not None:
        raise ValidationError("New Studio work cannot share another task's execution.")
    assets = ImageTaskAssets.from_dict(metadata.get("task_assets"))
    if assets.released_originals or assets.released_execution_copies:
        raise ValidationError("New image work cannot adopt released input content.")
    recipe.validate_assets(assets)
    if (
        recipe.publication_workspace is None
        or recipe.publication_workspace.reference != request.workspace_path
    ):
        raise ValidationError("Studio input adoption requires its accepted workspace binding.")
    state = (
        parse_json_dict(task.orchestration_state, reject_duplicate_keys=True)
        if task.orchestration_state
        else None
    )
    if not is_json_dict(state):
        raise ValidationError("New image work requires complete orchestration state.")
    context = OrchestrationContext.from_persisted_dict(state)
    execution = context.image_execution
    if execution is None:
        raise ValidationError("New Studio work requires an affirmative image execution record.")
    require_accepted_image_parameters(
        context, accepted=recipe.selected_candidate(execution.snapshot)
    )
    if execution.clock_observed_at_ms != deadline.accepted_at_ms:
        raise ValidationError("New Studio work requires its accepted clock checkpoint.")
    if (
        execution.execution_started_at_ms is not None
        or execution.policy is not ImageExecutionPolicy.STUDIO
        or execution.safety is not ImageExecutionSafety.UNATTEMPTED
    ):
        raise ValidationError("New Studio work must retain its unattempted execution authority.")
    if (
        execution.snapshot.runtime_id != authority.runtime_id
        or execution.snapshot.binding != context.image_binding
        or execution.snapshot.binding.operation != recipe.requested.operation
        or not context.execution_universal_ids
        or execution.snapshot.universal_id != context.execution_universal_ids[0]
    ):
        raise ValidationError("New Studio execution state does not match its accepted recipe.")
    if context.dedup_hash is not None or context.dedup_lead_task_id is not None:
        raise ValidationError("New Studio orchestration cannot coalesce independent submissions.")
    if dict(recipe.effective_request) != context.request_payload:
        raise ValidationError(
            "New Studio orchestration differs from its accepted effective request."
        )
    return assets


async def lookup_studio_submission(
    self: DatabaseTaskAdmissionOwnerProtocol, user_id: int, submission: StudioSubmissionRecord
) -> StudioInferenceAdmissionResult | None:
    return await self.core.reader.execute_read(lookup_studio_submission_query, user_id, submission)


async def accept_studio_inference_task(
    self: DatabaseTaskAdmissionOwnerProtocol,
    request: StudioInferenceAdmissionRequest,
    authority: TaskAdmissionAuthority,
) -> StudioInferenceAdmissionResult:
    policy = self.durable_acceptance_policy
    admission_failure = await durable_acceptance_disk_failure(
        policy, operation="database.tasks.studio_disk_admission"
    )
    result = await self.core.writer.queue_write_operation(
        sync_accept_studio_inference_task,
        request,
        authority,
        policy,
        admission_failure,
        enqueue_timeout=policy.acceptance_db_busy_timeout_sec,
        return_committed_result=True,
    )
    if result.follow_up_linked:
        notify_domain_event_outbox_dispatch_requested(self.event_bus)
    return result
