"""SoAI - Conditional image publication intents and late receipts [backend/database/repositories/tasks/image_publication.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3
from dataclasses import replace
from typing import TYPE_CHECKING

from core.errors.exceptions import SoAITimeoutError
from core.files.commit_receipt import FileCommitReceipt
from core.studio.follow_up_upscale import requested_follow_up_upscale
from core.studio.image_artifacts import (
    ImageArtifactAvailability,
    ImageProducedArtifact,
    ImagePublicationState,
)
from core.studio.image_execution import (
    ImageExecutionPolicy,
    ImageExecutionRecord,
    ImageExecutionSafety,
)
from core.studio.image_publication import global_image_artifact, validate_image_publication_receipt
from core.studio.operation_deadline import IMAGE_OPERATION_EXPIRED_MESSAGE
from core.studio.operation_policy import image_execution_expired
from core.tasks.status_policy import RUNNING_TASK_STATUS_VALUES
from core.timing.epoch import epoch_ms
from core.users.user_id import require_strict_user_id
from core.validation.strict_numbers import require_non_negative_int_strict
from database.repositories.tasks.image_queue_replay import (
    sync_image_queue_replay_permitted,
    sync_image_task_status_write_permitted,
)
from database.repositories.tasks.image_task_state import (
    PersistedImageTaskState,
    load_image_task_state,
    store_image_execution_checkpoint,
)
from database.repositories.tasks.studio_account_access import require_image_account_access
from database.repositories.tasks.studio_follow_ups import (
    notify_studio_follow_up_dispatch,
    sync_enqueue_studio_follow_up,
)

if TYPE_CHECKING:
    from database.repositories.tasks.internal_protocols import (
        DatabaseTasksCoreAndSecretsOwnerProtocol,
    )

__all__ = ("begin_image_publication", "record_image_publication")


def _owned_output(
    owned: PersistedImageTaskState,
    tracking_id: str,
    expected: ImageExecutionRecord,
    index: int,
) -> ImageProducedArtifact | None:
    require_non_negative_int_strict(index, error_message="Image output index must be nonnegative.")
    current = owned.execution
    terminal = owned.terminal
    owner = terminal.tracking_id if terminal is not None else owned.orchestration.get("tracking_id")
    if (
        owner != tracking_id
        or current.safety is not ImageExecutionSafety.OUTPUTS_STAGED
        or index >= len(current.outcomes)
    ):
        return None
    if current != expected:
        if terminal is not None and (
            not terminal.owner_settlement_pending
            or any(
                (
                    terminal.assets.released_originals,
                    terminal.assets.released_execution_copies,
                    terminal.released_output_stages,
                    terminal.cleanup_failures,
                )
            )
        ):
            return None
        if not expected.matches_checkpoint_allowing_availability(current):
            return None
    output = current.outcomes[index]
    return output if isinstance(output, ImageProducedArtifact) else None


async def begin_image_publication(
    self: DatabaseTasksCoreAndSecretsOwnerProtocol,
    task_id: str,
    tracking_id: str,
    expected: ImageExecutionRecord,
    index: int,
    *,
    recovering: bool = False,
) -> ImageExecutionRecord | None:
    return await self.core.writer.queue_write_operation(
        _begin_image_publication, task_id, tracking_id, expected, index, recovering
    )


def _begin_image_publication(
    connection: sqlite3.Connection,
    task_id: str,
    tracking_id: str,
    expected: ImageExecutionRecord,
    index: int,
    recovering: bool,
) -> ImageExecutionRecord | None:
    loaded = load_image_task_state(connection, task_id)
    if loaded is None:
        return None
    row, owned = loaded
    output = _owned_output(owned, tracking_id, expected, index)
    if (
        output is None
        or owned.terminal is not None
        or row.get("cancellation_requested_at_ms") is not None
        or row.get("status") not in RUNNING_TASK_STATUS_VALUES
    ):
        return None
    startable = {ImagePublicationState.UNSAVED}
    preceding = {ImagePublicationState.SAVED}
    if recovering:
        startable.add(ImagePublicationState.UNCERTAIN)
        preceding.add(ImagePublicationState.UNCERTAIN)
    if output.publication not in startable or any(
        isinstance(prior, ImageProducedArtifact) and prior.publication not in preceding
        for prior in owned.execution.outcomes[:index]
    ):
        return None
    now = epoch_ms()
    if not sync_image_task_status_write_permitted(
        connection, task_id, status=str(row["status"]), now_ms=now, require_running=True
    ):
        return None
    require_image_account_access(connection, row, owned)
    if output.publication is ImagePublicationState.UNSAVED and image_execution_expired(
        owned.execution, now_ms=now
    ):
        failure = SoAITimeoutError("The execution deadline has passed for new image publications.")
        failure.public_message = IMAGE_OPERATION_EXPIRED_MESSAGE
        raise failure
    if not sync_image_queue_replay_permitted(connection, task_id, now_ms=now):
        return None
    if output.publication is ImagePublicationState.UNCERTAIN:
        return owned.execution
    checkpoint = replace(
        owned.execution,
        outcomes=tuple(
            (
                replace(output, publication=ImagePublicationState.UNCERTAIN)
                if position == index
                else prior
            )
            for position, prior in enumerate(owned.execution.outcomes)
        ),
        update_sequence=owned.execution.update_sequence + 1,
    )
    return store_image_execution_checkpoint(connection, row, owned, checkpoint)


async def record_image_publication(
    self: DatabaseTasksCoreAndSecretsOwnerProtocol,
    task_id: str,
    tracking_id: str,
    expected: ImageExecutionRecord,
    index: int,
    receipt: FileCommitReceipt | None,
) -> ImageExecutionRecord | None:
    record, follow_up = await self.core.writer.queue_write_operation(
        _record_image_publication, task_id, tracking_id, expected, index, receipt
    )
    if follow_up:
        notify_studio_follow_up_dispatch(self)
    return record


def _record_image_publication(
    connection: sqlite3.Connection,
    task_id: str,
    tracking_id: str,
    expected: ImageExecutionRecord,
    index: int,
    receipt: FileCommitReceipt | None,
) -> tuple[ImageExecutionRecord | None, bool]:
    loaded = load_image_task_state(connection, task_id)
    if loaded is None:
        return None, False
    row, owned = loaded
    output = _owned_output(owned, tracking_id, expected, index)
    if output is None:
        return None, False
    if output.publication is ImagePublicationState.SAVED:
        return (owned.execution if output.receipt == receipt else None), False
    if output.publication is not ImagePublicationState.UNCERTAIN:
        return None, False
    follow_up = False
    if receipt is None:
        if owned.terminal is None or owned.execution.policy is not ImageExecutionPolicy.STUDIO:
            return None, False
        resolved = replace(output, publication=ImagePublicationState.UNSAVED)
    else:
        validate_image_publication_receipt(
            task_id,
            owned.execution.policy,
            owned.recipe.publication_workspace,
            global_image_artifact(owned.execution, output),
            receipt,
        )
        resolved = replace(
            output,
            publication=ImagePublicationState.SAVED,
            availability=ImageArtifactAvailability.AVAILABLE,
            verified_at_ms=epoch_ms(),
            receipt=receipt,
        )
        follow_up = requested_follow_up_upscale(owned.recipe.requested) is not None
    checkpoint = replace(
        owned.execution,
        outcomes=tuple(
            resolved if position == index else prior
            for position, prior in enumerate(owned.execution.outcomes)
        ),
        update_sequence=owned.execution.update_sequence + 1,
    )
    record = store_image_execution_checkpoint(connection, row, owned, checkpoint)
    if follow_up:
        sync_enqueue_studio_follow_up(
            connection,
            task_id,
            require_strict_user_id(row["user_id"]),
            owned.execution.global_output_index(index),
        )
    return record, follow_up
