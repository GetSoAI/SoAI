"""SoAI - Typed local image acceptance at the durable transaction boundary [backend/database/repositories/tasks/local_image_acceptance.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3

from core.database.task_requests import (
    CreateUnifiedTaskRequest,
    LocalImageAdmissionRequest,
    LocalImageUploadAdoption,
)
from core.errors.exceptions import ConcurrencyError, ValidationError
from core.serialization.json import serialize_json_compact_stable
from core.serialization.json_parsing import parse_json_dict
from core.studio.input_assets import ImageTaskAssets
from core.studio.operation_deadline import ImageOperationDeadline
from core.studio.task_metadata import IMAGE_TASK_METADATA_SECTIONS, has_image_task_metadata
from core.timing.epoch import epoch_ms
from core.types.json import JSONDict
from database.core.query_execution import sync_fetch_one_as_dict
from database.repositories.tasks.durable_acceptance_policy import DurableAcceptancePolicy
from database.repositories.tasks.image_asset_ownership import (
    require_image_acceptance_open,
    require_unadopted_image_inputs,
)
from database.repositories.tasks.orchestrator_queue_acceptance import (
    enforce_durable_acceptance_policy,
    insert_durable_inference_queue_item,
    insert_durable_inference_task,
)

__all__ = ("sync_accept_local_image_inference",)


def _adopted_metadata(
    conn: sqlite3.Connection, proposed: CreateUnifiedTaskRequest, adoption: LocalImageUploadAdoption
) -> JSONDict:
    row = sync_fetch_one_as_dict(
        conn.execute(
            "SELECT status, user_id, owner_id, owner_type, cancellation_id, cancellation_requested_at_ms, metadata, orchestration_state FROM unified_tasks WHERE task_id = ?",
            (proposed.task_id,),
        )
    )
    if row is None or adoption.expected_status not in {"working", "queued"}:
        raise ConcurrencyError(
            "The image upload is unavailable or terminal. Review the task and submit a new request."
        )
    state = row.get("orchestration_state")
    actual_state = (
        parse_json_dict(state, reject_duplicate_keys=True) if isinstance(state, str) else state
    )
    if (
        row.get("status") != adoption.expected_status
        or row.get("cancellation_requested_at_ms") is not None
        or any(
            row.get(field) != value
            for field, value in (
                ("user_id", proposed.user_id),
                ("owner_id", proposed.owner_id),
                ("owner_type", proposed.owner_type),
                ("cancellation_id", proposed.cancellation_id),
            )
        )
        or actual_state != adoption.expected_state
        or conn.execute(
            "SELECT 1 FROM orchestrator_queue_items WHERE task_id = ?", (proposed.task_id,)
        ).fetchone()
        is not None
    ):
        raise ConcurrencyError(
            "The image upload changed before acceptance. Review the task and submit a new request."
        )
    previous = row.get("metadata")
    metadata = (
        parse_json_dict(previous, reject_duplicate_keys=True) if isinstance(previous, str) else {}
    )
    if has_image_task_metadata(metadata):
        raise ConcurrencyError(
            "The image upload already has execution ownership or has an invalid image contract."
        )
    return metadata


def sync_accept_local_image_inference(
    conn: sqlite3.Connection,
    request: LocalImageAdmissionRequest,
    policy: DurableAcceptancePolicy,
) -> int:
    inference = request.inference
    proposed = inference.task
    if (
        proposed.task_id != inference.queue_item.task_id
        or proposed.status != "queued"
        or proposed.orchestration_state is None
    ):
        raise ValidationError(
            "Local image acceptance requires one queued task with execution state."
        )
    incoming = (
        parse_json_dict(proposed.metadata, reject_duplicate_keys=True) if proposed.metadata else {}
    )
    if "studio_submission" in incoming or not all(
        field in incoming for field in ("image_recipe", "operation_deadline", "task_assets")
    ):
        raise ConcurrencyError(
            "The image upload already has execution ownership or has an invalid image contract."
        )
    deadline = ImageOperationDeadline.from_dict(incoming["operation_deadline"])
    require_image_acceptance_open(
        deadline, request.admission_deadline, request.cancellation, now_ms=epoch_ms()
    )
    assets = ImageTaskAssets.from_dict(incoming["task_assets"])
    if assets.released_originals or assets.released_execution_copies:
        raise ValidationError("New image work cannot adopt released input content.")
    metadata = (
        _adopted_metadata(conn, proposed, request.adoption)
        if request.adoption is not None
        else None
    )
    require_unadopted_image_inputs(conn, assets, deadline, request.admission_deadline)
    if metadata is None:
        enforce_durable_acceptance_policy(conn, policy)
        enqueue_seq = insert_durable_inference_task(conn, inference)
    else:
        metadata.update(
            {field: incoming[field] for field in IMAGE_TASK_METADATA_SECTIONS if field in incoming}
        )
        enforce_durable_acceptance_policy(conn, policy)
        conn.execute(
            "UPDATE unified_tasks SET status = ?, metadata = ?, orchestration_state = ?, updated_at_ms = ? WHERE task_id = ?",
            (
                proposed.status,
                serialize_json_compact_stable(metadata),
                proposed.orchestration_state,
                epoch_ms(),
                proposed.task_id,
            ),
        )
        enqueue_seq = insert_durable_inference_queue_item(conn, inference)
    require_image_acceptance_open(
        deadline, request.admission_deadline, request.cancellation, now_ms=epoch_ms()
    )
    return enqueue_seq
