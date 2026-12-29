"""SoAI - Deferred inference execution outcomes [backend/orchestrator/execution/invocation_outcome.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.di.validation import require_dependencies
from core.errors.error_types import ErrorType
from core.errors.payload import ErrorPublicPayload
from core.tasks.task import Task
from orchestrator.scheduling.model_eligibility_result import ModelEligibilityResult

if TYPE_CHECKING:
    from core.database.protocols import DatabaseOperationStatusProtocol
    from core.errors.exceptions import DatabaseError
    from core.studio.image_execution_snapshot import ImageExecutionSnapshot
    from core.studio.protocols_execution import ImageExecutionPersistenceProtocol
    from core.tasks.protocols import TaskCancellationBinderProtocol, TaskFinalizerTrackerProtocol

    type DeferredInferenceOutcome = RoutingRejection | DeferredExecutionFailure | TranslationInvocationResult | StudioInvocationResult
    type InferenceExecutionOutcome = bool | DeferredInferenceOutcome

__all__ = ("RoutingRejection", "DeferredExecutionFailure", "ImageAttemptAuthorization")


@dataclass(frozen=True, slots=True)
class ImageAttemptAuthorization:
    snapshot: ImageExecutionSnapshot
    database: ImageExecutionPersistenceProtocol
    finalizers: TaskFinalizerTrackerProtocol
    cancellation_binder: TaskCancellationBinderProtocol
    operation_status: DatabaseOperationStatusProtocol

    def __post_init__(self) -> None:
        require_dependencies(
            owner="ImageAttemptAuthorization",
            snapshot=self.snapshot,
            database=self.database,
            finalizers=self.finalizers,
            cancellation_binder=self.cancellation_binder,
            operation_status=self.operation_status,
        )


@dataclass(frozen=True, slots=True)
class RoutingRejection:
    task: Task
    eligibility: ModelEligibilityResult


@dataclass(frozen=True, slots=True)
class DeferredExecutionFailure:
    task: Task
    reason: str
    allow_failover: bool
    error_type: ErrorType
    reason_is_public: bool = False
    public_error: ErrorPublicPayload | None = None


@dataclass(frozen=True, slots=True)
class TranslationInvocationResult:
    task: Task
    failure_message: str | None = None
    cancelled: bool = False


@dataclass(frozen=True, slots=True)
class StudioInvocationResult:
    task: Task
    persistence_failure: DatabaseError | None = None
