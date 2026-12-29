"""SoAI - Attempt-owned image output staging transitions [backend/database/repositories/tasks/image_output_staging.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3
from dataclasses import replace
from typing import TYPE_CHECKING

from core.errors.exceptions import ValidationError
from core.studio.image_artifacts import ImageProducedArtifact, ImagePublicationState
from core.studio.image_execution import ImageExecutionRecord, ImageExecutionSafety
from database.repositories.tasks.image_task_state import (
    PersistedImageTaskState,
    load_image_task_state,
    store_image_execution_checkpoint,
)

if TYPE_CHECKING:
    from core.studio.image_artifacts import ImageArtifactOutcome
    from database.repositories.tasks.internal_protocols import (
        DatabaseTasksCoreAndSecretsOwnerProtocol,
    )

__all__ = ("stage_image_output", "complete_image_output_staging")


def _owns_output_staging(
    owned: PersistedImageTaskState, expected: ImageExecutionRecord, tracking_id: str
) -> bool:
    if (
        owned.execution.to_dict() != expected.to_dict()
        or owned.execution.safety is not ImageExecutionSafety.MAY_HAVE_EXECUTED
    ):
        return False
    if owned.terminal is not None:
        return owned.terminal.owner_settlement_pending and owned.terminal.tracking_id == tracking_id
    return owned.orchestration.get("tracking_id") == tracking_id


async def stage_image_output(
    self: DatabaseTasksCoreAndSecretsOwnerProtocol,
    task_id: str,
    tracking_id: str,
    expected: ImageExecutionRecord,
    output: ImageProducedArtifact,
) -> ImageExecutionRecord | None:
    return await self.core.writer.queue_write_operation(
        _stage_image_output, task_id, tracking_id, expected, output
    )


async def complete_image_output_staging(
    self: DatabaseTasksCoreAndSecretsOwnerProtocol,
    task_id: str,
    tracking_id: str,
    expected: ImageExecutionRecord,
    outcomes: tuple[ImageArtifactOutcome, ...],
) -> ImageExecutionRecord | None:
    return await self.core.writer.queue_write_operation(
        _complete_image_output_staging, task_id, tracking_id, expected, outcomes
    )


def _stage_image_output(
    connection: sqlite3.Connection,
    task_id: str,
    tracking_id: str,
    expected: ImageExecutionRecord,
    output: ImageProducedArtifact,
) -> ImageExecutionRecord | None:
    loaded = load_image_task_state(connection, task_id)
    if loaded is None:
        return None
    row, owned = loaded
    execution = owned.execution
    if not _owns_output_staging(owned, expected, tracking_id):
        return None
    if any(
        prior.staged.file_identity.matches_file_object(output.staged.file_identity)
        for prior in execution.pending_output_stages
    ):
        raise ValidationError("Image output stages must contain independent private bytes.")
    checkpoint = replace(
        execution,
        pending_output_stages=(*execution.pending_output_stages, output),
        update_sequence=execution.update_sequence + 1,
    )
    return store_image_execution_checkpoint(connection, row, owned, checkpoint)


def _complete_image_output_staging(
    connection: sqlite3.Connection,
    task_id: str,
    tracking_id: str,
    expected: ImageExecutionRecord,
    outcomes: tuple[ImageArtifactOutcome, ...],
) -> ImageExecutionRecord | None:
    loaded = load_image_task_state(connection, task_id)
    if loaded is None:
        return None
    row, owned = loaded
    execution = owned.execution
    if not _owns_output_staging(owned, expected, tracking_id):
        return None
    produced = tuple(outcome for outcome in outcomes if isinstance(outcome, ImageProducedArtifact))
    if any(outcome.publication is not ImagePublicationState.UNSAVED for outcome in produced):
        raise ValidationError("Image output staging cannot invent publication facts.")
    if produced != execution.pending_output_stages:
        raise ValidationError("Image output manifest differs from its recorded private stages.")
    checkpoint = replace(
        execution,
        safety=ImageExecutionSafety.OUTPUTS_STAGED,
        outcomes=outcomes,
        pending_output_stages=(),
        update_sequence=execution.update_sequence + 1,
    )
    return store_image_execution_checkpoint(connection, row, owned, checkpoint)
