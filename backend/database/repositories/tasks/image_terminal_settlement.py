"""SoAI - Conditional image terminal resource settlement [backend/database/repositories/tasks/image_terminal_settlement.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3
from dataclasses import replace
from typing import TYPE_CHECKING

import aiosqlite

from core.errors.exceptions import ValidationError
from core.studio.image_terminal_result import ImageTerminalResult
from core.tasks.type_catalog import TASK_TYPE_STUDIO_JOB
from database.core.query_execution import query_to_dicts, sync_fetch_one_scalar
from database.core.sqlite_numbers import coerce_required_nonempty_str_from_sqlite_row
from database.repositories.tasks.image_task_state import (
    load_image_task_state,
    store_image_execution_checkpoint,
)
from database.repositories.tasks.studio_deletion_claims import (
    studio_original_reclaim_authority_sql,
)
from database.schema_scripts.unified_tasks import TERMINAL_RESOURCE_CLEANUP_PREDICATE

if TYPE_CHECKING:
    from database.repositories.tasks.internal_protocols import (
        DatabaseTasksCoreAndSecretsOwnerProtocol,
    )

__all__ = ("query_unsettled_terminal_image_task_ids", "record_image_terminal_settlement")


async def query_unsettled_terminal_image_task_ids(
    self: DatabaseTasksCoreAndSecretsOwnerProtocol, *, after_task_id: str, limit: int
) -> list[str]:
    return await self.core.reader.execute_read(
        _query_unsettled_terminal_image_task_ids, after_task_id, limit
    )


async def _query_unsettled_terminal_image_task_ids(
    connection: aiosqlite.Connection, after_task_id: str, limit: int
) -> list[str]:
    rows = await query_to_dicts(
        connection,
        f"""SELECT task_id FROM unified_tasks
            WHERE task_id > ? AND {TERMINAL_RESOURCE_CLEANUP_PREDICATE}
                AND (task_type <> ?
                     OR json_type(metadata, '$.image_recipe') IS NOT NULL
                     OR json_type(result, '$.image_execution') = 'object')
            ORDER BY task_id ASC LIMIT ?""",
        (after_task_id, TASK_TYPE_STUDIO_JOB, limit),
    )
    return [coerce_required_nonempty_str_from_sqlite_row(row, "task_id") for row in rows]


async def record_image_terminal_settlement(
    self: DatabaseTasksCoreAndSecretsOwnerProtocol,
    task_id: str,
    expected: ImageTerminalResult,
    settled: ImageTerminalResult,
    *,
    reclaim_deleted_original: bool = False,
) -> ImageTerminalResult | None:
    return await self.core.writer.queue_write_operation(
        _record_image_terminal_settlement, task_id, expected, settled, reclaim_deleted_original
    )


def _record_image_terminal_settlement(
    connection: sqlite3.Connection,
    task_id: str,
    expected: ImageTerminalResult,
    settled: ImageTerminalResult,
    reclaim_deleted_original: bool,
) -> ImageTerminalResult | None:
    loaded = load_image_task_state(connection, task_id)
    if loaded is None:
        return None
    row, owned = loaded
    current = owned.terminal
    if (
        current is None
        or replace(current, execution=expected.execution) != expected
        or not expected.execution.matches_checkpoint_allowing_availability(current.execution)
    ):
        return None
    if (
        settled.tracking_id != expected.tracking_id
        or settled.execution.to_dict() != expected.execution.to_dict()
        or settled.failure != expected.failure
    ):
        raise ValidationError("Image cleanup cannot replace its recorded execution or content.")
    if (
        not expected.assets.released_originals.issubset(settled.assets.released_originals)
        or not expected.assets.released_execution_copies.issubset(
            settled.assets.released_execution_copies
        )
        or not expected.released_output_stages.issubset(settled.released_output_stages)
    ):
        raise ValidationError("Image cleanup cannot erase established resource release facts.")
    released_retained = expected.retained_original_indices & settled.assets.released_originals
    if reclaim_deleted_original:
        if (
            not current.settled
            or not current.retained_original_indices
            or sync_fetch_one_scalar(
                connection.execute(
                    f"SELECT {studio_original_reclaim_authority_sql()}", (row["user_id"], task_id)
                )
            )
            != 1
        ):
            return None
        if settled.assets.inputs != current.assets.inputs:
            old = current.assets.inputs[0]
            if not settled.assets.inputs:
                raise ValidationError("Edit original reconciliation requires its accepted input.")
            new = settled.assets.inputs[0]
            if (
                current.assets.inputs[1:] != settled.assets.inputs[1:]
                or replace(new, original=old.original) != old
                or replace(
                    new.original,
                    root_identity=old.original.root_identity,
                    file_identity=old.original.file_identity,
                )
                != old.original
                or new.original.root_identity == old.original.root_identity
                or replace(settled.assets, inputs=current.assets.inputs) != current.assets
            ):
                raise ValidationError(
                    "Reconciled original must retain its accepted path and bytes."
                )
    elif settled.assets.inputs != expected.assets.inputs or released_retained:
        raise ValidationError("Ordinary image cleanup cannot release the retained edit original.")
    if (
        expected.resources_settled
        and settled.owner_settlement_pending
        and not expected.execution.has_workspace_publication_to_reconcile
    ):
        raise ValidationError("Completed image cleanup cannot acquire new resource ownership.")
    if settled == expected:
        return current
    checkpoint = replace(current.execution, update_sequence=current.execution.update_sequence + 1)
    committed = store_image_execution_checkpoint(
        connection,
        row,
        owned,
        checkpoint,
        terminal_result=replace(settled, execution=checkpoint),
    )
    return replace(settled, execution=committed)
