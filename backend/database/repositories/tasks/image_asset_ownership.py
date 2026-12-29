"""SoAI - Private image content adoption authority in retained task records [backend/database/repositories/tasks/image_asset_ownership.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3
from contextlib import aclosing, closing
from typing import TYPE_CHECKING

import aiosqlite

from core.concurrency.deadlines import MonotonicDeadline
from core.concurrency.protocols import CancellationTokenProtocol
from core.errors.exceptions import ConflictError, StateError
from core.files.commit_receipt import FileCommitReceipt
from core.media.image_request_errors import build_image_request_validation_error
from core.serialization.json import serialize_json_compact_stable_strict
from core.studio.input_assets import ImageTaskAssets
from core.studio.operation_deadline import ImageOperationDeadline
from core.timing.epoch import epoch_ms
from database.core.query_execution import query_iter_dicts, sync_iter_dicts
from database.core.sqlite_values import SQLiteRowDict
from database.repositories.tasks.image_task_state import decode_image_task_state
from database.repositories.tasks.record_rejection import decode_retained_task_record

if TYPE_CHECKING:
    from database.repositories.tasks.internal_protocols import DatabaseTasksQueueCoreOwnerProtocol

__all__ = (
    "image_input_assets_are_adopted",
    "private_image_receipts_are_adopted",
    "require_image_acceptance_open",
    "require_unadopted_image_inputs",
)


def require_image_acceptance_open(
    deadline: ImageOperationDeadline,
    admission_deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
    *,
    now_ms: int,
) -> None:
    cancellation.raise_if_cancelled()
    deadline.require_open_for_acceptance(now_ms=now_ms, admission_deadline=admission_deadline)


_IMAGE_OWNERS = """
SELECT task.task_id, task.status, task.metadata, task.orchestration_state, task.result
  FROM (
    SELECT DISTINCT ownership.task_id
      FROM json_each(?) AS requested
      CROSS JOIN private_image_asset_lookup AS ownership ON ownership.lookup_key = requested.value
  ) AS candidates
  CROSS JOIN unified_tasks AS task ON task.task_id = candidates.task_id
"""


def _lookup_keys(receipts: tuple[FileCommitReceipt, ...]) -> str:
    return serialize_json_compact_stable_strict(
        sorted(
            {
                key
                for receipt in receipts
                for key in (
                    f"root:{receipt.root_path}",
                    f"file:{receipt.file_identity.device}:{receipt.file_identity.inode}",
                )
            }
        )
    )


def _owns_content(row: SQLiteRowDict, expected: tuple[FileCommitReceipt, ...]) -> bool:
    metadata = decode_retained_task_record(row.get("metadata"))
    if metadata is not None and metadata.get("image_record_rejected") is True:
        return True
    owned = decode_image_task_state(row)
    if owned is None:
        raise StateError("An indexed private image owner has no retained image record.")
    receipts = owned.assets.owned_receipts
    if owned.terminal is not None:
        receipts += tuple(
            receipt
            for index, receipt in enumerate(owned.terminal.private_output_stages)
            if index not in owned.terminal.released_output_stages
        )
    else:
        receipts += tuple(output.staged for output in owned.execution.produced_artifacts)
    for requested in expected:
        for recorded in receipts:
            if requested.file_identity.matches_file_object(recorded.file_identity):
                return True
            if (requested.root_path, requested.relative_path) == (
                recorded.root_path,
                recorded.relative_path,
            ):
                raise StateError("The indexed private image path has conflicting file identities.")
    return False


async def _private_image_receipts_are_adopted_query(
    connection: aiosqlite.Connection, receipts: tuple[FileCommitReceipt, ...]
) -> bool:
    if not receipts:
        return False
    async with aclosing(
        query_iter_dicts(connection, _IMAGE_OWNERS, (_lookup_keys(receipts),))
    ) as rows:
        async for row in rows:
            if _owns_content(row, receipts):
                return True
    return False


async def private_image_receipts_are_adopted(
    self: DatabaseTasksQueueCoreOwnerProtocol, receipts: tuple[FileCommitReceipt, ...]
) -> bool:
    return await self.core.reader.execute_read(_private_image_receipts_are_adopted_query, receipts)


async def image_input_assets_are_adopted(
    self: DatabaseTasksQueueCoreOwnerProtocol, assets: ImageTaskAssets
) -> bool:
    return await private_image_receipts_are_adopted(self, assets.owned_receipts)


def require_unadopted_image_inputs(
    connection: sqlite3.Connection,
    assets: ImageTaskAssets,
    deadline: ImageOperationDeadline,
    admission_deadline: MonotonicDeadline,
) -> None:
    expected = assets.owned_receipts
    if not expected:
        return
    with closing(
        sync_iter_dicts(connection.execute(_IMAGE_OWNERS, (_lookup_keys(expected),)))
    ) as rows:
        for row in rows:
            now = epoch_ms()
            if (
                admission_deadline.expired()
                or now < deadline.accepted_at_ms
                or now >= deadline.expires_at_ms
            ):
                raise build_image_request_validation_error(
                    "The image deadline expired or its accepted clock changed during input adoption. Submit a new request.",
                    reason="image_deadline_expired",
                )
            if _owns_content(row, expected):
                error = ConflictError("Private image inputs are already owned by accepted work.")
                error.public_message = (
                    "These private image inputs already belong to an accepted operation. "
                    "Select the source images again and use a new submission identity."
                )
                raise error
