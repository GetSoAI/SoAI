"""SoAI - Strict persisted image task ownership decoding [backend/database/repositories/tasks/image_task_state.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, replace

from core.errors.exceptions import PayloadTooLargeError, StateError, ValidationError
from core.serialization.json import serialize_json_compact_stable_strict
from core.serialization.json_parsing import parse_json_dict
from core.studio.accepted_parameters import (
    require_accepted_image_member_parameters,
    require_accepted_image_parameters,
)
from core.studio.image_execution import ImageExecutionPolicy, ImageExecutionRecord
from core.studio.image_recipe import ImageRecipeRecord
from core.studio.image_terminal_result import ImageTerminalResult
from core.studio.input_assets import ImageTaskAssets
from core.studio.operation_deadline import ImageOperationDeadline
from core.studio.task_metadata import has_image_task_metadata, resolve_image_task_recipe
from core.tasks.metadata_json import parse_task_metadata_dict
from core.tasks.orchestration_context import OrchestrationContext
from core.tasks.status_policy import TERMINAL_TASK_STATUS_VALUES
from core.timing.epoch import epoch_ms
from core.types.json import JSONDict
from core.users.user_id import require_strict_user_id
from database.core.query_execution import sync_fetch_one_as_dict
from database.core.sqlite_values import SQLiteRowDict
from database.repositories.event_outbox.studio_changes import sync_enqueue_studio_creations_changed

__all__ = (
    "PersistedImageTaskState",
    "decode_image_task_state",
    "load_image_task_state",
    "store_image_execution_checkpoint",
)

_IMAGE_EXECUTION_FIELD = "image_execution"


@dataclass(frozen=True, slots=True)
class PersistedImageTaskState:
    metadata: JSONDict
    orchestration: JSONDict
    execution: ImageExecutionRecord
    assets: ImageTaskAssets
    deadline: ImageOperationDeadline
    terminal: ImageTerminalResult | None
    recipe: ImageRecipeRecord
    active_context: OrchestrationContext | None

    @property
    def private_resources_released_for_purge(self) -> bool:
        return (
            self.terminal is not None and self.terminal.settled and not self.assets.owned_receipts
        )


def decode_image_task_state(row: SQLiteRowDict) -> PersistedImageTaskState | None:
    raw_metadata = row.get("metadata")
    task_type = row.get("task_type")
    metadata = (
        parse_task_metadata_dict(
            raw_metadata,
            task_type=task_type if isinstance(task_type, str) else None,
            reject_duplicate_keys=True,
        )
        if isinstance(raw_metadata, str)
        else {}
    )
    raw_state = row.get("orchestration_state")
    if not has_image_task_metadata(metadata) and (
        not isinstance(raw_state, str) or _IMAGE_EXECUTION_FIELD not in raw_state
    ):
        return None
    state = (
        parse_json_dict(raw_state, reject_duplicate_keys=True) if isinstance(raw_state, str) else {}
    )
    if not has_image_task_metadata(metadata) and _IMAGE_EXECUTION_FIELD not in state:
        return None
    deadline = ImageOperationDeadline.from_dict(metadata.get("operation_deadline"))
    assets = ImageTaskAssets.from_dict(metadata.get("task_assets"))
    terminal = None
    context = None
    request_payload = None
    accepted_parameters: tuple[JSONDict, int] | None = None
    if row.get("status") in TERMINAL_TASK_STATUS_VALUES:
        raw_result = row.get("result")
        if not isinstance(raw_result, str):
            raise StateError("Terminal image work has no retained ownership result.")
        terminal = ImageTerminalResult.from_dict(
            parse_json_dict(raw_result, reject_duplicate_keys=True)
        )
        if terminal.failure is not None and row.get("status") != "failed":
            raise StateError("Only failed image tasks can retain a terminal failure cause.")
        execution = terminal.execution
        assets = terminal.assets
    else:
        context = OrchestrationContext.from_persisted_dict(state)
        active_execution = context.image_execution
        if active_execution is None:
            raise ValidationError("Accepted image work has no persisted execution authority.")
        execution = active_execution
        accepted_parameters = require_accepted_image_parameters(context)
        request_payload = context.request_payload
    if (
        execution.execution_started_at_ms is not None
        and execution.execution_started_at_ms < deadline.accepted_at_ms
    ):
        raise StateError("Image execution start precedes acceptance.")
    if execution.clock_observed_at_ms < deadline.accepted_at_ms:
        raise StateError("Image clock checkpoint precedes its accepted deadline.")
    recipe = resolve_image_task_recipe(metadata, execution, request_payload)
    if accepted_parameters is not None:
        require_accepted_image_member_parameters(
            recipe.selected_candidate(execution.snapshot),
            execution.snapshot.binding,
            *accepted_parameters,
        )
    recipe.validate_assets(assets)
    try:
        recipe.resources.validate_inputs(assets.inputs)
        recipe.resources.validate_output_stages(execution.produced_artifacts)
    except PayloadTooLargeError as failure:
        raise StateError(
            "Retained image resources exceed their accepted ownership limits."
        ) from failure
    return PersistedImageTaskState(
        metadata,
        state,
        execution,
        assets,
        deadline,
        terminal,
        recipe,
        context,
    )


def load_image_task_state(
    connection: sqlite3.Connection, task_id: str
) -> tuple[SQLiteRowDict, PersistedImageTaskState] | None:
    row = sync_fetch_one_as_dict(
        connection.execute("SELECT * FROM unified_tasks WHERE task_id = ?", (task_id,))
    )
    if row is None:
        return None
    owned = decode_image_task_state(row)
    if owned is None:
        raise StateError("Image execution requires accepted image ownership.")
    return row, owned


def store_image_execution_checkpoint(
    connection: sqlite3.Connection,
    row: SQLiteRowDict,
    owned: PersistedImageTaskState,
    execution: ImageExecutionRecord,
    *,
    terminal_result: ImageTerminalResult | None = None,
) -> ImageExecutionRecord:
    owned.recipe.resources.validate_output_stages(execution.produced_artifacts)
    if (
        execution.execution_started_at_ms != owned.execution.execution_started_at_ms
        or execution.execution_duration_ms != owned.execution.execution_duration_ms
    ):
        raise StateError("Image output checkpoint cannot change its execution timing.")
    if execution.clock_observed_at_ms != owned.execution.clock_observed_at_ms:
        raise StateError("Image output checkpoint cannot replace its clock authority.")
    if (
        execution.maximum_attempts != owned.execution.maximum_attempts
        or execution.authorized_attempts != owned.execution.authorized_attempts
    ):
        raise StateError("Image output checkpoint cannot change its accepted attempt budget.")
    if execution.archived_outputs != owned.execution.archived_outputs:
        raise StateError("Image output checkpoint cannot replace its settled Studio outputs.")
    if (
        execution.update_sequence != owned.execution.update_sequence + 1
        or execution.policy != owned.execution.policy
        or execution.output_count != owned.execution.output_count
        or execution.snapshot.to_dict() != owned.execution.snapshot.to_dict()
        or execution.attempt_token != owned.execution.attempt_token
    ):
        raise StateError("Image output checkpoint cannot replace its execution authority.")
    if terminal_result is not None and (
        owned.terminal is None
        or terminal_result.tracking_id != owned.terminal.tracking_id
        or terminal_result.execution != execution
        or terminal_result.failure != owned.terminal.failure
    ):
        raise StateError("Image terminal checkpoint differs from its persisted authority.")
    result = row.get("result")
    cleanup_pending = False
    studio_cleanup_changed = False
    execution = replace(
        execution, clock_observed_at_ms=max(execution.clock_observed_at_ms, epoch_ms())
    )
    if owned.terminal is not None:
        selected = terminal_result if terminal_result is not None else owned.terminal
        terminal = replace(selected, execution=execution)
        cleanup_pending = not terminal.settled
        studio_cleanup_changed = (
            execution.policy is ImageExecutionPolicy.STUDIO
            and owned.terminal.settled != terminal.settled
        )
        result = serialize_json_compact_stable_strict(terminal.to_dict())
        state = None
    else:
        state_payload = dict(owned.orchestration)
        state_payload[_IMAGE_EXECUTION_FIELD] = execution.to_dict()
        state = serialize_json_compact_stable_strict(state_payload)
    changed = connection.execute(
        """UPDATE unified_tasks SET orchestration_state = ?, result = ?,
               resource_cleanup_pending = ?, updated_at_ms = ?
           WHERE task_id = ? AND status = ? AND orchestration_state IS ? AND result IS ?""",
        (
            state,
            result,
            cleanup_pending,
            epoch_ms(),
            row["task_id"],
            row["status"],
            row.get("orchestration_state"),
            row.get("result"),
        ),
    ).rowcount
    if changed != 1:
        raise StateError("Image output checkpoint lost its persisted owner.")
    if studio_cleanup_changed:
        task_id = row["task_id"]
        if not isinstance(task_id, str) or not task_id:
            raise StateError("Studio cleanup requires a persisted task identity.")
        sync_enqueue_studio_creations_changed(
            connection, require_strict_user_id(row["user_id"]), (task_id,)
        )
    return execution
