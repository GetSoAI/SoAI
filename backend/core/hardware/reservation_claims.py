"""SoAI - Disk reservation write claim helpers [backend/core/hardware/reservation_claims.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator, Generator
from contextlib import asynccontextmanager, contextmanager
from functools import partial
from typing import TYPE_CHECKING

from core.concurrency.cancellation_cleanup import cancellation_cleanup, deliver_pending_cancellation
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.errors.exceptions import StateError
from core.hardware.protocols_storage import DiskSpaceReservationLeaseProtocol
from core.hardware.reservation_exceptions import (
    DISK_RESERVATION_OPERATION_EXCEPTIONS,
    preserve_primary_exception_cleanup_failure,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

    from core.concurrency.bounded_blocking import BoundedBlockingPool
    from core.concurrency.deadlines import MonotonicDeadline
    from core.hardware.protocols_storage import DiskSpaceReservationProviderProtocol
    from core.types.json import JSONValue

__all__ = ("claim_reserved_write", "scoped_disk_reservation")

_SCOPE_FAILURES: tuple[type[BaseException], ...] = (
    asyncio.CancelledError,
    *DISK_RESERVATION_OPERATION_EXCEPTIONS,
)


@asynccontextmanager
async def scoped_disk_reservation(
    storage: DiskSpaceReservationProviderProtocol,
    *,
    path: str,
    required_bytes: int,
    operation: str,
    pool: BoundedBlockingPool | None,
    deadline: MonotonicDeadline | None,
    details: Mapping[str, JSONValue] | None = None,
) -> AsyncGenerator[DiskSpaceReservationLeaseProtocol]:
    lease = await run_joined_thread_call(
        partial(
            storage.reserve_disk_space,
            path=path,
            required_bytes=required_bytes,
            operation=operation,
            details=details,
        ),
        task_name=f"{operation}-reserve",
        pool=pool,
        admission_deadline=deadline,
        retain_resources_until_complete=True,
        preserve_cancellation_requests=True,
        cancelled_result_cleanup=lambda acquired: acquired.release(),
        cancelled_result_cleanup_pool=pool,
    )
    primary: BaseException | None = None
    try:
        yield lease
    except _SCOPE_FAILURES as failure:
        primary = failure
        raise
    finally:
        try:
            await cancellation_cleanup(
                run_joined_thread_call(
                    lease.release,
                    task_name=f"{operation}-release",
                    pool=pool,
                    retain_resources_until_complete=True,
                ),
                retain_resources_until_complete=True,
            )
        except DISK_RESERVATION_OPERATION_EXCEPTIONS as failure:
            preserve_primary_exception_cleanup_failure(
                primary, failure, cleanup_action="Release scoped disk reservation"
            )
    await deliver_pending_cancellation()


@contextmanager
def claim_reserved_write(
    reservation: DiskSpaceReservationLeaseProtocol | None,
    *,
    size_bytes: int,
) -> Generator[None]:
    if size_bytes <= 0:
        yield
        return
    if reservation is None:
        raise StateError("Disk reservation is required for positive writes.")
    with reservation.claim_write_bytes(size_bytes) as claim:
        try:
            yield
        except DISK_RESERVATION_OPERATION_EXCEPTIONS as write_exception:
            try:
                claim.commit()
            except DISK_RESERVATION_OPERATION_EXCEPTIONS as commit_exception:
                preserve_primary_exception_cleanup_failure(
                    write_exception,
                    commit_exception,
                    cleanup_action="Disk reservation claim commit after write failure",
                )
            raise
        claim.commit()
