"""SoAI - Bounded guarded file-lock acquisition with backoff [backend/core/files/lock_acquisition_retry.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator, Generator
from contextlib import asynccontextmanager, contextmanager
from typing import TYPE_CHECKING

from filelock import Timeout

from core.errors.exceptions import SoAITimeoutError
from core.files.locking import async_guarded_file_lock, guarded_file_lock
from core.timing.constants import FILE_LOCK_RETRY_INTERVAL_SEC, MODERATE_DELAY_SEC
from core.timing.retry_backoff import compute_exponential_backoff_seconds
from core.timing.sleep import sleep_seconds

if TYPE_CHECKING:
    from core.concurrency.deadlines import MonotonicDeadline

__all__ = (
    "LOCK_ACQUISITION_ATTEMPTS",
    "async_retrying_guarded_file_lock",
    "retrying_guarded_file_lock",
)

LOCK_ACQUISITION_ATTEMPTS = 3
_LOCK_RETRY_JITTER_RATIO = 0.2


def _retry_delay_seconds(attempt_index: int) -> float:
    return compute_exponential_backoff_seconds(
        attempt_index,
        base_seconds=FILE_LOCK_RETRY_INTERVAL_SEC,
        maximum_seconds=MODERATE_DELAY_SEC,
        jitter_ratio=_LOCK_RETRY_JITTER_RATIO,
    )


def _acquisition_exhausted_error(
    exception: Timeout,
    *,
    timeout_seconds: float,
    operation: str,
    exhausted_message: str,
) -> SoAITimeoutError:
    return SoAITimeoutError(
        exhausted_message,
        details={
            "acquisition_attempts": LOCK_ACQUISITION_ATTEMPTS,
            "per_attempt_timeout_seconds": timeout_seconds,
        },
        operation=operation,
        cause=exception,
    )


@contextmanager
def retrying_guarded_file_lock(
    lock_path: str,
    *,
    timeout_seconds: float,
    operation: str,
    exhausted_message: str,
    deadline: MonotonicDeadline | None = None,
) -> Generator[None]:
    for attempt_index in range(LOCK_ACQUISITION_ATTEMPTS):
        attempt_timeout = timeout_seconds
        if deadline is not None:
            remaining = deadline.remaining_seconds()
            if remaining == 0:
                raise SoAITimeoutError(exhausted_message, operation=operation)
            attempt_timeout = min(timeout_seconds, remaining) if timeout_seconds >= 0 else remaining
        entered = False
        try:
            with guarded_file_lock(lock_path, timeout=attempt_timeout):
                if deadline is not None and deadline.expired():
                    raise SoAITimeoutError(exhausted_message, operation=operation)
                entered = True
                yield
                return
        except Timeout as exception:
            if entered:
                raise
            if attempt_index >= LOCK_ACQUISITION_ATTEMPTS - 1:
                raise _acquisition_exhausted_error(
                    exception,
                    timeout_seconds=timeout_seconds,
                    operation=operation,
                    exhausted_message=exhausted_message,
                ) from exception
            retry_delay = _retry_delay_seconds(attempt_index)
            if deadline is not None:
                retry_delay = min(retry_delay, deadline.remaining_seconds())
            sleep_seconds(retry_delay)


@asynccontextmanager
async def async_retrying_guarded_file_lock(
    lock_path: str,
    *,
    timeout_seconds: float,
    operation: str,
    exhausted_message: str,
    preserve_lock_file: bool = False,
) -> AsyncGenerator[None]:
    for attempt_index in range(LOCK_ACQUISITION_ATTEMPTS):
        entered = False
        try:
            async with async_guarded_file_lock(
                lock_path, timeout=timeout_seconds, preserve_lock_file=preserve_lock_file
            ):
                entered = True
                yield
                return
        except Timeout as exception:
            if entered:
                raise
            if attempt_index >= LOCK_ACQUISITION_ATTEMPTS - 1:
                raise _acquisition_exhausted_error(
                    exception,
                    timeout_seconds=timeout_seconds,
                    operation=operation,
                    exhausted_message=exhausted_message,
                ) from exception
            await asyncio.sleep(_retry_delay_seconds(attempt_index))
