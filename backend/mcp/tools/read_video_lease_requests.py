"""SoAI - Scoped read_video lease admission and attempt ownership [backend/mcp/tools/read_video_lease_requests.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import secrets
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING

from core.concurrency.cancellation_cleanup import cancellation_cleanup, deliver_pending_cancellation
from core.database.operation_status import DatabaseOperationStatusValue
from core.database.write_acceptance import resolve_write_outcome, write_operation_id
from core.errors.exceptions import SoAIError, StateError
from core.hardware.reservation_exceptions import (
    DISK_RESERVATION_OPERATION_EXCEPTIONS,
    preserve_primary_exception_cleanup_failure,
)
from core.media.job_storage import build_media_scratch_directory
from core.read_video.enums import ReadVideoLeaseResult
from core.read_video.operations import ReadVideoLeaseOutcome, ReadVideoLeaseRequest
from mcp.tools.error import MCPToolError
from mcp.tools.read_video_engine_lease import busy_error, release_and_cleanup
from mcp.tools.read_video_progress_tracker import resolve_read_video_lease_ttl_ms

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

    from core.media.job_storage import MediaJobPaths
    from core.read_video.records import ReadVideoJobRecord
    from mcp.tools.read_video_engine_types import ReadVideoEngineDeps, ReadVideoEngineRequest

__all__ = ("scoped_read_video_lease",)

_ATTEMPT_FAILURES: tuple[type[BaseException], ...] = (
    asyncio.CancelledError,
    *DISK_RESERVATION_OPERATION_EXCEPTIONS,
)


@asynccontextmanager
async def scoped_read_video_lease(
    job: ReadVideoJobRecord,
    request: ReadVideoEngineRequest,
    *,
    deps: ReadVideoEngineDeps,
    paths: MediaJobPaths,
) -> AsyncGenerator[tuple[ReadVideoLeaseOutcome, str, str]]:
    token = secrets.token_hex(16)
    scratch = build_media_scratch_directory(paths, token)
    release_required = False

    async def admit(now_ms: int) -> ReadVideoLeaseOutcome:
        nonlocal release_required
        lease_request = ReadVideoLeaseRequest(
            job_id=job.job_id,
            lease_token=token,
            lease_owner=request.lease_owner,
            lease_expires_at_ms=now_ms + resolve_read_video_lease_ttl_ms(deps.config),
            now_ms=now_ms,
            active_task_id=request.active_task_id,
            active_tool_call_id=request.active_tool_call_id,
            max_active_jobs=None if request.cancel else deps.config.max_active_jobs,
        )
        try:
            outcome = await deps.repository.acquire_lease(lease_request)
        except SoAIError as failure:
            if not write_operation_id(failure):
                raise
            release_required = True
            status = await resolve_write_outcome(
                failure, deps.task_registry.database_operation_status
            )
            if status is not DatabaseOperationStatusValue.COMMITTED:
                release_required = False
                raise
            current = await deps.repository.get_job_by_id(job.job_id)
            if current is None or current.lease_token != token:
                raise
            outcome = ReadVideoLeaseOutcome(ReadVideoLeaseResult.ACQUIRED, current)
        release_required = outcome.result is ReadVideoLeaseResult.ACQUIRED
        return outcome

    primary: BaseException | None = None
    try:
        async with deps.mutation_locks.lock(paths.job_root):
            outcome = await cancellation_cleanup(
                admit(deps.clock()), retain_resources_until_complete=True
            )
            await deliver_pending_cancellation()
        if outcome.result is ReadVideoLeaseResult.BUSY:
            raise busy_error(outcome.job or job)
        if outcome.result is ReadVideoLeaseResult.CAPACITY_REACHED:
            raise MCPToolError(
                -32603,
                "Too many active read_video jobs.",
                data={"owner_key": request.owner_key, "limit": deps.config.max_active_jobs},
            )
        if outcome.result is ReadVideoLeaseResult.NOT_FOUND:
            raise MCPToolError(-32602, "read_video job was not found.")
        if outcome.job is None:
            raise StateError("read_video lease admission did not return its job.")
        yield outcome, token, scratch
    except _ATTEMPT_FAILURES as failure:
        primary = failure
        raise
    finally:
        if release_required:
            try:
                await cancellation_cleanup(
                    release_and_cleanup(
                        deps.repository,
                        job.job_id,
                        token,
                        scratch,
                        deps.clock(),
                        pool=deps.file_content_pool,
                    ),
                    retain_resources_until_complete=True,
                )
            except DISK_RESERVATION_OPERATION_EXCEPTIONS as failure:
                preserve_primary_exception_cleanup_failure(
                    primary, failure, cleanup_action="Clean read_video attempt"
                )
    await deliver_pending_cancellation()
