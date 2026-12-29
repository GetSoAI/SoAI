"""SoAI - Translation invocation dependencies [backend/orchestrator/execution/translation_dependencies.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass

from core.di.validation import require_dependencies
from core.tasks.protocols import (
    TaskCancellationBinderProtocol,
    TaskFinalizerTrackerProtocol,
    TaskRegistryProtocol,
)
from core.translation.protocols import TranslationPreparationProtocol
from orchestrator.execution.internal_protocols import ActiveInferenceRegistryProtocol
from orchestrator.queueing.internal_protocols import QueueServiceView

__all__ = ("TranslationExecutionDependencies",)


@dataclass(frozen=True, slots=True)
class TranslationExecutionDependencies:
    preparation: TranslationPreparationProtocol
    registry: TaskRegistryProtocol
    active_inferences: ActiveInferenceRegistryProtocol
    queue: QueueServiceView
    finalizers: TaskFinalizerTrackerProtocol
    cancellation_binder: TaskCancellationBinderProtocol

    def __post_init__(self) -> None:
        require_dependencies(
            owner="TranslationExecutionDependencies",
            preparation=self.preparation,
            registry=self.registry,
            active_inferences=self.active_inferences,
            queue=self.queue,
            finalizers=self.finalizers,
            cancellation_binder=self.cancellation_binder,
        )
