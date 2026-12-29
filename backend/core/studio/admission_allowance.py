"""SoAI - Shared bound on retained unaccepted image admissions [backend/core/studio/admission_allowance.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from typing import Final

from core.concurrency.deadlines import MonotonicDeadline
from core.errors.exceptions import ServiceUnavailableError, StateError
from core.validation.strict_numbers import require_positive_int_strict

__all__ = (
    "IMAGE_PROMPT_PREFLIGHT_CAPACITY",
    "RETAINED_IMAGE_ADMISSION_CAPACITY",
    "ImageAdmissionAllowance",
    "ImageAdmissionLease",
)

RETAINED_IMAGE_ADMISSION_CAPACITY: Final = 4
IMAGE_PROMPT_PREFLIGHT_CAPACITY: Final = 2


class ImageAdmissionLease:
    __slots__ = ("_handed_off", "_released", "_semaphore")

    def __init__(self, semaphore: asyncio.Semaphore) -> None:
        self._semaphore = semaphore
        self._released = False
        self._handed_off = False

    def hand_off(self) -> ImageAdmissionLease:
        if self._released or self._handed_off:
            raise StateError("An image admission allowance can be handed off only once.")
        self._handed_off = True
        return self

    def release(self) -> None:
        if self._released:
            return
        self._released = True
        self._semaphore.release()

    def release_if_retained(self) -> None:
        if not self._handed_off:
            self.release()


class ImageAdmissionAllowance:
    __slots__ = ("_semaphore", "capacity")

    def __init__(self, capacity: int) -> None:
        self.capacity = require_positive_int_strict(
            capacity, error_message="Image admission allowance must be positive."
        )
        self._semaphore = asyncio.Semaphore(capacity)

    async def acquire(self, deadline: MonotonicDeadline) -> ImageAdmissionLease:
        if deadline.expired():
            raise TimeoutError("The image admission deadline expired before capacity acquisition.")
        try:
            async with asyncio.timeout_at(deadline.deadline_monotonic):
                await self._semaphore.acquire()
        except TimeoutError as exception:
            busy = ServiceUnavailableError(
                "No image admission allowance became available before the deadline."
            )
            busy.public_message = (
                "Too many image requests are being prepared right now. Retry in a moment."
            )
            busy.public_details = {"reason": "image_admission_busy"}
            raise busy from exception
        if deadline.expired():
            self._semaphore.release()
            raise TimeoutError("The image admission deadline expired during capacity acquisition.")
        return ImageAdmissionLease(self._semaphore)
