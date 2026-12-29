"""SoAI - Studio orchestration service dependencies [backend/core/studio/orchestration_dependencies.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.database.task_requests import CreateDurableInferenceTaskRequest
from core.di.validation import require_dependencies

if TYPE_CHECKING:
    from core.orchestrator.protocols_lifecycle import InferenceAdmissionRequest
    from core.studio.protocols import ImageExecutionPreparationProtocol, StudioImagePlanningProtocol
    from core.tasks.task import Task

__all__ = ("StudioImageOrchestrationDependencies",)


@dataclass(frozen=True, slots=True)
class StudioImageOrchestrationDependencies:
    prepare_request: Callable[[InferenceAdmissionRequest], Awaitable[Task]]
    prepare_execution: ImageExecutionPreparationProtocol
    build_inference: Callable[[Task], CreateDurableInferenceTaskRequest]
    notify_created: Callable[[Task], Awaitable[None]]
    cancel_scope: Callable[[str, str], Awaitable[None]]
    interrupt_scope: Callable[[str, str], Awaitable[None]]
    planner: StudioImagePlanningProtocol
    shutdown_event: asyncio.Event
    quiescent_event: asyncio.Event

    def __post_init__(self) -> None:
        require_dependencies(
            owner="StudioImageOrchestrationDependencies",
            prepare_request=self.prepare_request,
            prepare_execution=self.prepare_execution,
            build_inference=self.build_inference,
            notify_created=self.notify_created,
            cancel_scope=self.cancel_scope,
            interrupt_scope=self.interrupt_scope,
            planner=self.planner,
            shutdown_event=self.shutdown_event,
            quiescent_event=self.quiescent_event,
        )
