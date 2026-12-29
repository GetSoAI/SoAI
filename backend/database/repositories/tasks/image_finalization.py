"""SoAI - Image terminal write authority and committed ownership [backend/database/repositories/tasks/image_finalization.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, replace

from core.errors.exceptions import StateError
from core.errors.payload import ErrorPublicPayload
from core.media.image_outcome_fields import decode_image_failure, encode_image_failure
from core.studio.image_execution import (
    ImageExecutionSafety,
)
from core.studio.image_terminal_result import ImageFinalizationClaim, ImageTerminalResult
from core.studio.operation_policy import image_execution_expired
from core.tasks.status_policy import ACTIVE_TASK_STATUS_VALUES
from core.tasks.task_public_fields import TaskTerminalFields, resolve_public_task_terminal_fields
from core.types.json import is_json_dict
from database.core.sqlite_values import SQLiteRowDict
from database.repositories.tasks.image_task_state import decode_image_task_state
from database.repositories.tasks.studio_account_access import require_image_account_access

__all__ = ("ImageFinalizationDecision", "resolve_image_finalization")


@dataclass(frozen=True, slots=True)
class ImageFinalizationDecision:
    authorized: bool
    terminal: ImageTerminalResult | None = None
    submission_namespace: str | None = None


def resolve_image_finalization(
    connection: sqlite3.Connection,
    row: SQLiteRowDict | None,
    fields: TaskTerminalFields,
    claim: ImageFinalizationClaim | None,
    now_ms: int,
) -> ImageFinalizationDecision:
    status = fields.status.value
    if row is None or row.get("status") not in ACTIVE_TASK_STATUS_VALUES:
        return ImageFinalizationDecision(authorized=True)
    owned = decode_image_task_state(row)
    if owned is None:
        if claim is not None:
            raise StateError("Image finalization cannot attach image semantics to legacy work.")
        return ImageFinalizationDecision(authorized=True)
    execution = owned.execution
    if (
        claim is None
        or not claim.execution.matches_checkpoint_allowing_availability(execution)
        or claim.tracking_id != owned.orchestration.get("tracking_id")
        or claim.expected_status != row.get("status")
    ):
        return ImageFinalizationDecision(authorized=False)
    failure = claim.failure
    if failure is not None and (
        status != "failed"
        or fields.public_error_message != failure.message
        or fields.error_type is not None
        and fields.error_type != failure.code
    ):
        raise StateError("Image finalization has conflicting public failure authority.")
    if status == "failed" and failure is None:
        public_fields = resolve_public_task_terminal_fields(replace(fields, error_code=None))
        failure = decode_image_failure(
            encode_image_failure(
                ErrorPublicPayload(
                    code=fields.error_type or "server_error",
                    message=public_fields.error_message or "Task failed.",
                )
            )
        )
    terminal = ImageTerminalResult(
        execution=execution,
        assets=owned.assets,
        tracking_id=claim.tracking_id,
        owner_settlement_pending=claim.owner_settlement_required
        or execution.safety
        in {ImageExecutionSafety.MAY_HAVE_EXECUTED, ImageExecutionSafety.OUTPUTS_STAGED},
        failure=failure,
    )
    if row.get("cancellation_requested_at_ms") is not None and status != "cancelled":
        return ImageFinalizationDecision(authorized=False)
    if status == "completed":
        if (
            not terminal.all_outputs_saved
            or now_ms < owned.deadline.accepted_at_ms
            or now_ms < execution.clock_observed_at_ms
            or (
                not execution.has_settled_studio_output
                and image_execution_expired(owned.execution, now_ms=now_ms)
            )
        ):
            return ImageFinalizationDecision(authorized=False)
        require_image_account_access(connection, row, owned)
    submission = owned.metadata.get("studio_submission")
    namespace = submission.get("namespace") if is_json_dict(submission) else None
    return ImageFinalizationDecision(
        authorized=True,
        terminal=terminal,
        submission_namespace=namespace if isinstance(namespace, str) else None,
    )
