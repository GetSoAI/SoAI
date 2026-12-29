"""SoAI - Durable admission of Studio follow-up upscales [backend/features/studio/follow_up_upscales.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from functools import partial

from core.concurrency.cancellation import TaskCancelledError
from core.concurrency.context import create_system_cancellation_id
from core.di.validation import require_dependencies
from core.errors.exceptions import (
    ConfigurationError,
    ConflictError,
    DurableDeliveryDeferredError,
    NotFoundError,
    PayloadTooLargeError,
    SecurityError,
    SoAIError,
    SoAITimeoutError,
    StateError,
    ValidationError,
)
from core.errors.public_projection import project_public_error
from core.errors.recoverable_exceptions import RECOVERABLE_EXCEPTIONS
from core.events.protocols import DurableEventDeliveryProtocol
from core.events.types_base import Event
from core.events.types_tasks import StudioFollowUpUpscaleRequestedEvent
from core.logging.trace import get_logger
from core.media.image_outcome_fields import encode_image_failure
from core.runtime.request_context import RequestContext
from core.state.errors import DatabaseTimeoutError, DatabaseWriteAcceptanceUnresolvedError
from core.studio.admission_allowance import ImageAdmissionAllowance
from core.studio.follow_up_upscale import StudioFollowUpObsoleteError
from core.studio.operation_deadline import ImageOperationDeadline
from core.studio.protocols import (
    StudioImageSubmissionProtocol,
)
from core.studio.protocols_storage import (
    StudioFollowUpTasksProtocol,
)
from core.studio.submission import (
    StudioFollowUpSource,
    build_studio_follow_up_request_id,
    build_studio_task_id,
)
from core.tasks.asyncio_task_spawner import spawn_tracked_task
from core.tasks.logging import log_task_exception
from core.tasks.protocols import TaskCancellationBinderProtocol, TaskFinalizerTrackerProtocol
from core.timing.epoch import epoch_ms

__all__ = ("StudioFollowUpUpscales", "StudioFollowUpUpscalesDependencies")

LOGGER_NAME = "SoAI.features.studio.follow_up_upscales"
_OWNER = "studio-follow-up"
_TRANSIENT_FAILURES = (*RECOVERABLE_EXCEPTIONS, TaskCancelledError, OSError)

_USER_CORRECTABLE_FAILURES = (
    ValidationError,
    NotFoundError,
    ConflictError,
    SecurityError,
    ConfigurationError,
    PayloadTooLargeError,
)


@dataclass(frozen=True, slots=True)
class StudioFollowUpUpscalesDependencies:
    tasks: StudioFollowUpTasksProtocol
    submission: StudioImageSubmissionProtocol
    durable_delivery: DurableEventDeliveryProtocol
    admission: ImageAdmissionAllowance
    cancellation_binder: TaskCancellationBinderProtocol
    finalizers: TaskFinalizerTrackerProtocol

    def __post_init__(self) -> None:
        require_dependencies(
            owner="StudioFollowUpUpscalesDependencies",
            tasks=self.tasks,
            submission=self.submission,
            durable_delivery=self.durable_delivery,
            admission=self.admission,
            cancellation_binder=self.cancellation_binder,
            finalizers=self.finalizers,
        )


class StudioFollowUpUpscales:
    def __init__(self, deps: StudioFollowUpUpscalesDependencies) -> None:
        self._deps = deps
        self._active: dict[str, asyncio.Task[None] | None] = {}

    async def start(self) -> None:
        self._deps.durable_delivery.subscribe(StudioFollowUpUpscaleRequestedEvent, self._admit)

    async def _admit(self, event: Event) -> None:
        if not isinstance(event, StudioFollowUpUpscaleRequestedEvent):
            return
        request_id = build_studio_follow_up_request_id(event.task_id, event.output_index)
        child_id = build_studio_task_id(event.user_id, request_id, "studio_follow_up")
        if child_id in self._active:
            raise DurableDeliveryDeferredError("Studio follow-up admission is in progress.")
        if len(self._active) >= self._deps.admission.capacity:
            raise DurableDeliveryDeferredError("Studio follow-up admission capacity is in use.")
        self._active[child_id] = None
        try:
            source = await self._deps.tasks.read_studio_follow_up_source(
                event.task_id, event.output_index
            )
            if source is None:
                return
            if source.user_id != event.user_id:
                raise ValidationError("A Studio follow-up upscale event names another account.")
            cancellation_id = create_system_cancellation_id(_OWNER)
            self._active[child_id] = spawn_tracked_task(
                self._admit_pending(event, source, request_id, cancellation_id),
                name=f"studio-follow-up-{child_id}",
                cancellation_binder=self._deps.cancellation_binder,
                cancellation_id=cancellation_id,
                owner=_OWNER,
                finalizer_tracker=self._deps.finalizers,
                owner_observes_result=True,
                done_callback=partial(self._admission_finished, child_id),
            )
        finally:
            if self._active[child_id] is None:
                del self._active[child_id]
        raise DurableDeliveryDeferredError("Studio follow-up admission is in progress.")

    def _admission_finished(self, child_id: str, task: asyncio.Task[None]) -> None:
        if self._active.get(child_id) is task:
            del self._active[child_id]

        if not task.cancelled() and (failure := task.exception()) is not None:
            if not isinstance(failure, _TRANSIENT_FAILURES):
                log_task_exception(task, get_logger(LOGGER_NAME))

    async def _admit_pending(
        self,
        event: StudioFollowUpUpscaleRequestedEvent,
        source: StudioFollowUpSource,
        request_id: str,
        cancellation_id: str,
    ) -> None:
        tasks = self._deps.tasks
        if source.cancelled:
            await tasks.settle_studio_follow_up(event.task_id, event.output_index, "cancelled")
            return
        if source.request is None:
            failure = NotFoundError("The saved image is no longer available for upscaling.")
            failure.public_message = (
                "The saved image is no longer available. Upscale another saved output instead."
            )
            await self._fail(event, failure)
            return
        duration = source.admission_duration_ms
        if duration is None:
            raise StateError("Studio follow-up source has no accepted admission allowance.")
        started_at_ms = round(event.timestamp * 1000)
        deadline = ImageOperationDeadline(started_at_ms, duration, started_at_ms + duration)
        now_ms = epoch_ms()
        if not deadline.accepted_at_ms <= now_ms < deadline.expires_at_ms:
            await self._expire(event)
            return
        budget = deadline.restore_execution_budget(now_ms=now_ms)
        submission = self._deps.submission
        try:
            async with asyncio.timeout_at(budget.deadline.deadline_monotonic):
                runtime_id = await submission.current_runtime_id()
                accepted = await submission.submit(
                    request_id=request_id,
                    runtime_id=runtime_id,
                    request=source.request,
                    context=RequestContext(
                        trace_id=cancellation_id,
                        client_ip="internal",
                        user_id=source.user_id,
                        cancellation_id=cancellation_id,
                    ),
                    namespace="studio_follow_up",
                    admission_deadline=deadline,
                )
        except StudioFollowUpObsoleteError:
            await tasks.settle_studio_follow_up(event.task_id, event.output_index, "cancelled")
            return
        except (
            DatabaseTimeoutError,
            DatabaseWriteAcceptanceUnresolvedError,
            SoAITimeoutError,
            TimeoutError,
        ) as exception:
            if budget.deadline.expired():
                await self._expire(event)
                return
            if isinstance(exception, TimeoutError):
                raise
            await tasks.settle_studio_follow_up(event.task_id, event.output_index, None)
            return
        except _USER_CORRECTABLE_FAILURES as failure:
            if (failure.public_details or {}).get("reason") not in {
                "stale_runtime_context",
                "image_deadline_expired",
            }:
                await self._fail(event, failure)
            return
        if not accepted.created:
            await tasks.settle_studio_follow_up(
                event.task_id, event.output_index, "admitted", child_task_id=accepted.task_id
            )

    async def _expire(self, event: StudioFollowUpUpscaleRequestedEvent) -> None:
        failure = SoAITimeoutError("The automatic upscale admission window is no longer valid.")
        failure.public_message = (
            "The automatic upscale could not start in time. Upscale the saved image again."
        )
        await self._fail(event, failure)

    async def _fail(self, event: StudioFollowUpUpscaleRequestedEvent, failure: SoAIError) -> None:
        await self._deps.tasks.settle_studio_follow_up(
            event.task_id,
            event.output_index,
            "failed",
            error=encode_image_failure(project_public_error(failure)),
        )
