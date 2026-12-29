"""SoAI - Attempt-scoped Studio inference telemetry [backend/orchestrator/execution/image_inference_progress.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import time
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING

from core.errors.exception_logging import log_handled_exception
from core.errors.recoverable_exceptions import RECOVERABLE_EXCEPTIONS
from core.events.types_tasks import TaskProgressEvent
from core.logging.trace import get_logger
from core.studio.image_output_preparation import studio_output_conversion
from core.studio.inference_progress import StudioInferenceProgress
from core.tasks.enums import TaskStatus
from core.tasks.orchestration_authority import is_current_execution_attempt
from core.tasks.progress_events import compute_progress_percent
from core.timing.constants import RESPONSIVE_TIMEOUT_SEC

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

    from core.concurrency.cancellation import CancellationToken
    from core.media.image_runtime_result import ImageProducedOutput
    from core.studio.image_recipe import ImageRecipeRecord
    from core.studio.runtime_ownership import ImageRuntimeOwnership
    from core.tasks.task import Task
    from orchestrator.execution.image_result_dependencies import (
        ImageResultDependencies,
        ImageResultProgress,
    )

__all__ = ("ImageInferenceProgress", "studio_conversion_progress")

LOGGER_NAME = "SoAI.orchestrator.execution.image_inference_progress"
OPERATION_IMAGE_INFERENCE_PROGRESS = "orchestrator.execution.image_inference_progress"
_MINIMUM_SAMPLE_INTERVAL_NS = 250_000_000
_NS_PER_MICROSECOND = 1_000


class ImageInferenceProgress:
    def __init__(
        self,
        deps: ImageResultDependencies,
        task: Task,
        output_index: int,
        cancellation: CancellationToken,
        ownership: ImageRuntimeOwnership,
    ) -> None:
        self._deps = deps
        self._task = task
        self._output_index = output_index
        self._cancellation = cancellation
        self._ownership = ownership
        self._last: StudioInferenceProgress | None = None
        self._last_sample_ns = 0
        self._closed = False

    async def report(self, completed_steps: int | None, total_steps: int | None) -> None:
        if completed_steps is None or total_steps is None:
            await self.close()
            return
        if (
            self._closed
            or self._cancellation.thread_event.is_set()
            or self._ownership.native_stopped.is_set()
        ):
            return
        previous = self._last
        now = time.monotonic_ns()
        if previous is not None and (
            now - self._last_sample_ns < _MINIMUM_SAMPLE_INTERVAL_NS
            or completed_steps <= (previous.completed_steps or 0)
            or total_steps != previous.total_steps
        ):
            return
        try:
            async with asyncio.timeout(RESPONSIVE_TIMEOUT_SEC):
                current = await self._deps.registry.get(self._task.task_id)
        except RECOVERABLE_EXCEPTIONS as exception:
            log_handled_exception(
                get_logger(LOGGER_NAME),
                exception,
                message="Image progress is unavailable for the current attempt.",
                operation=OPERATION_IMAGE_INFERENCE_PROGRESS,
                details={"task_id": self._task.task_id},
            )
            await self.close()
            return
        if (
            self._closed
            or self._cancellation.thread_event.is_set()
            or self._ownership.native_stopped.is_set()
        ):
            return
        if (
            current is None
            or current.status is not TaskStatus.PROCESSING
            or current.cancellation_requested_at_ms is not None
            or not is_current_execution_attempt(
                self._task, current, allow_availability_updates=True
            )
        ):
            return
        sample = StudioInferenceProgress(
            self._output_index, now // _NS_PER_MICROSECOND, completed_steps, total_steps
        )
        if await self._deps.active_inferences.record_studio_progress(self._task, sample):
            self._last = sample
            self._last_sample_ns = now
            if self._closed:
                await self.close()
                return
            _publish(self._deps, self._task, sample)

    async def close(self) -> None:
        self._closed = True
        previous = self._last
        if previous is None:
            return
        cleared = StudioInferenceProgress(
            self._output_index,
            max(previous.revision + 1, time.monotonic_ns() // _NS_PER_MICROSECOND),
            None,
            None,
        )
        if await self._deps.active_inferences.record_studio_progress(
            self._task, cleared, closing_revision=previous.revision
        ):
            _publish(self._deps, self._task, cleared)
        if self._last is previous:
            self._last = None


def _publish(deps: ImageResultDependencies, task: Task, sample: StudioInferenceProgress) -> None:
    deps.registry.event_bus.try_publish_nowait(
        TaskProgressEvent(
            percent=compute_progress_percent(task.progress_current or 0, task.progress_total, None),
            message="",
            task_id=task.task_id,
            user_id=task.user_id,
            studio_inference_progress=sample.to_dict(),
        )
    )


@asynccontextmanager
async def studio_conversion_progress(
    deps: ImageResultDependencies,
    progress: ImageResultProgress,
    output: ImageProducedOutput,
    recipe: ImageRecipeRecord,
) -> AsyncGenerator[None]:
    if studio_output_conversion(recipe, output) is None:
        yield
        return
    task = progress.task
    index = progress.execution.global_output_index(output.index)
    revision = time.monotonic_ns() // _NS_PER_MICROSECOND
    sample = StudioInferenceProgress(index, revision, None, None, converting=True)
    recorded = await deps.active_inferences.record_studio_progress(task, sample)
    if recorded:
        _publish(deps, task, sample)
    try:
        yield
    finally:
        if recorded:
            cleared = StudioInferenceProgress(
                index, max(revision + 1, time.monotonic_ns() // _NS_PER_MICROSECOND), None, None
            )
            if await deps.active_inferences.record_studio_progress(
                task, cleared, closing_revision=revision
            ):
                _publish(deps, task, cleared)
