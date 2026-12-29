"""SoAI - MCP read_video lease finalization, release, and cleanup helpers [backend/mcp/tools/read_video_engine_lease.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.concurrency.joined_thread_call import run_joined_thread_call
from core.database.operation_status import DatabaseOperationStatusValue
from core.database.write_acceptance import resolve_write_outcome, write_operation_id
from core.errors.exceptions import SoAIError
from core.filesystem.directory_removal import remove_directory_tree_if_present
from core.hardware.reservation_exceptions import (
    DISK_RESERVATION_OPERATION_EXCEPTIONS,
    preserve_primary_exception_cleanup_failure,
)
from core.read_video.enums import ReadVideoJobStatus
from mcp.tools.error import MCPToolError
from mcp.tools.read_video_progress_payload import build_read_video_progress_payload

if TYPE_CHECKING:
    from core.concurrency.bounded_blocking import BoundedBlockingPool
    from core.database.protocols import DatabaseOperationStatusProtocol
    from core.read_video.protocols_database import DatabaseReadVideoJobsProtocol
    from core.read_video.records import ReadVideoJobRecord

__all__ = (
    "busy_error",
    "finalize_with_lease",
    "has_live_lease",
    "release_and_cleanup",
    "require_read_video_lease_write",
)


def busy_error(job: ReadVideoJobRecord) -> MCPToolError:
    return MCPToolError(
        -32603,
        "read_video job is already being processed.",
        data={
            "job_id": job.job_id,
            "task_id": job.active_task_id,
            "progress": build_read_video_progress_payload(job),
        },
    )


def require_read_video_lease_write(accepted: bool) -> None:
    if not accepted:
        raise MCPToolError(-32603, "read_video lost its durable processing lease.")


def has_live_lease(job: ReadVideoJobRecord, now_ms: int) -> bool:
    return (
        job.lease_token is not None
        and job.lease_expires_at_ms is not None
        and job.lease_expires_at_ms >= now_ms
    )


async def finalize_with_lease(
    repository: DatabaseReadVideoJobsProtocol,
    job_id: str,
    lease_token: str,
    status: ReadVideoJobStatus,
    now_ms: int,
    *,
    operation_status: DatabaseOperationStatusProtocol,
    error_code: str | None = None,
    error_message: str | None = None,
) -> bool:
    try:
        return await repository.finalize_job(
            job_id, lease_token, status, error_code, error_message, now_ms
        )
    except SoAIError as failure:
        if (
            write_operation_id(failure)
            and await resolve_write_outcome(failure, operation_status)
            is DatabaseOperationStatusValue.COMMITTED
        ):
            current = await repository.get_job_by_id(job_id)
            return current is not None and current.status == status and current.lease_token is None
        raise


async def release_and_cleanup(
    repository: DatabaseReadVideoJobsProtocol,
    job_id: str,
    lease_token: str,
    scratch_dir: str | None,
    now_ms: int,
    *,
    pool: BoundedBlockingPool | None,
) -> None:
    primary: Exception | None = None
    try:
        if scratch_dir is not None:
            await run_joined_thread_call(
                remove_directory_tree_if_present,
                scratch_dir,
                task_name="clean-read-video-attempt",
                pool=pool,
                retain_resources_until_complete=True,
                preserve_cancellation_requests=True,
            )
    except DISK_RESERVATION_OPERATION_EXCEPTIONS as failure:
        primary = failure
        raise
    finally:
        try:
            await repository.release_lease(job_id, lease_token, now_ms)
        except DISK_RESERVATION_OPERATION_EXCEPTIONS as failure:
            preserve_primary_exception_cleanup_failure(
                primary, failure, cleanup_action="Release read_video lease"
            )
