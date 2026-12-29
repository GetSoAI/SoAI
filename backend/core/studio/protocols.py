"""SoAI - Cross-subsystem Studio protocols [backend/core/studio/protocols.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from collections.abc import Awaitable
from contextlib import AbstractAsyncContextManager
from typing import TYPE_CHECKING, Protocol

from core.files.commit_preconditions import FilePublicationRecovery
from core.files.commit_receipt import FileCommitReceipt

if TYPE_CHECKING:
    from core.concurrency.bounded_blocking import BoundedBlockingPool
    from core.concurrency.deadlines import MonotonicDeadline
    from core.concurrency.protocols import CancellationTokenProtocol
    from core.files.file_identity import FileIdentity
    from core.files.protocols_explorer import FileSystemRootScopeProtocol
    from core.media.image_runtime_result import ImageProducedOutput
    from core.orchestrator.execution_plan import ExecutionPlan
    from core.runtime.instance_record import RuntimeInstanceRecord
    from core.runtime.request_context import RequestContext
    from core.studio.admission_inputs import ImageAdmissionInputs
    from core.studio.artifact_refresh import StudioArtifactSnapshot
    from core.studio.execution_preparation import ImageCapturePreparation, ImagePreparedExecution
    from core.studio.follow_up_upscale import StudioFollowUpAdmission
    from core.studio.image_artifacts import ImageProducedArtifact
    from core.studio.image_capture import (
        ImageCaptureOutcome,
        ImageInputCaptureRequest,
        ImageInputPreparationResult,
    )
    from core.studio.image_cleanup import ImageInputReleaseResult, ImagePrivateReleaseResult
    from core.studio.image_execution import ImageExecutionPolicy
    from core.studio.image_file_resources import ImageFileOperationResources, ImagePreparedWorkspace
    from core.studio.image_storage_paths import ImageStoragePaths
    from core.studio.image_tool_capability import StudioImageToolCapability
    from core.studio.inference_admission import StudioInferenceAdmissionResult
    from core.studio.input_assets import ImageTaskAssets
    from core.studio.operation_deadline import ImageOperationDeadline
    from core.studio.original_edit_delivery import OriginalEditDelivery
    from core.studio.resource_budget import ImageCapturePolicy, ImageResourceBudget
    from core.studio.submission import StudioSubmissionNamespace
    from core.studio.tool_intent import StudioConversationLineage
    from core.studio.workspace_binding import ImageWorkspaceBinding
    from core.tasks.orchestration_context import OrchestrationContext
    from core.tasks.task import Task
    from core.tool_calls.current_tool_call import CurrentToolCallIdentity
    from core.types.json import JSONDict, JSONValue

__all__ = (
    "ImageAssetsLeaseProtocol",
    "ImageExecutionPreparationProtocol",
    "ImageInputCleanupProtocol",
    "ImageInputFilesProtocol",
    "ImageOutputPublicationProtocol",
    "ImageOutputStagingProtocol",
    "ImagePrivateCleanupProtocol",
    "ImageReceiptCheckProtocol",
    "ImageReceiptReadProtocol",
    "ImageRuntimeContextProtocol",
    "ImageWorkspaceCaptureProtocol",
    "ImageWorkspacePreparationProtocol",
    "RestoredImageOriginalProtocol",
    "StudioAccountImageSettlement",
    "StudioImageArtifactsProtocol",
    "StudioInferenceProgressReader",
    "StudioImagePlanningProtocol",
    "StudioImageSubmissionProtocol",
)


class StudioAccountImageSettlement(Protocol):
    async def __call__(self, task: Task, *, reclaim_deleted_original: bool = False) -> None: ...


class ImageRuntimeContextProtocol(Protocol):
    async def __call__(self) -> RuntimeInstanceRecord | None: ...


class StudioInferenceProgressReader(Protocol):
    async def read_studio_progress(self, user_id: int, task_id: str) -> JSONDict | None: ...


class ImageExecutionPreparationProtocol(Protocol):
    async def __call__(
        self,
        task: Task,
        inputs: ImageAdmissionInputs,
        *,
        runtime_id: str,
        deadline: ImageOperationDeadline,
        policy: ImageExecutionPolicy,
        resources: ImageResourceBudget,
        cancellation: CancellationTokenProtocol,
        follow_up: StudioFollowUpAdmission | None = None,
    ) -> ImagePreparedExecution: ...


class StudioImagePlanningProtocol(Protocol):
    async def project_studio_image_candidates(self) -> JSONDict: ...

    async def resolve_studio_image_tool_capabilities(
        self, *, upscale_model: str | None = None
    ) -> tuple[StudioImageToolCapability, ...]: ...

    async def resolve_image_capture_preparation(
        self, task: Task, context: OrchestrationContext
    ) -> ImageCapturePreparation: ...

    async def resolve_image_submission_plan(
        self,
        task: Task,
        context: OrchestrationContext,
        assets: ImageTaskAssets,
        *,
        execution_policy: ImageExecutionPolicy,
        resources: ImageResourceBudget,
    ) -> ExecutionPlan: ...


class StudioImageSubmissionProtocol(Protocol):
    async def context(self) -> JSONDict: ...

    async def current_runtime_id(self) -> str: ...

    async def image_tool_capabilities(
        self, user_id: int
    ) -> tuple[StudioImageToolCapability, ...]: ...

    async def infer_conversation_source(
        self, lineage: StudioConversationLineage, workspace_path: str
    ) -> JSONDict | None: ...

    async def submit(
        self,
        *,
        request_id: str,
        runtime_id: str,
        request: JSONValue,
        context: RequestContext,
        namespace: StudioSubmissionNamespace = "studio",
        admission_deadline: ImageOperationDeadline | None = None,
        tool_execution_duration_ms: int | None = None,
        tool_call_identity: CurrentToolCallIdentity | None = None,
        original_delivery: OriginalEditDelivery | None = None,
    ) -> StudioInferenceAdmissionResult: ...


class ImageInputFilesProtocol(Protocol):
    def create_workspace_scope(self, workspace_path: str) -> FileSystemRootScopeProtocol: ...

    async def acknowledge_image_capture(
        self, assets: ImageTaskAssets, *, pool: BoundedBlockingPool, deadline: MonotonicDeadline
    ) -> None: ...

    def defer_image_capture_recovery(self, assets: ImageTaskAssets) -> None: ...

    def start_image_input_capture(
        self,
        request: ImageInputCaptureRequest,
        *,
        paths: ImageStoragePaths,
        resources: ImageFileOperationResources,
        deadline: MonotonicDeadline,
        cancellation: CancellationTokenProtocol,
        owner_observes_result: bool = False,
    ) -> asyncio.Task[ImageCaptureOutcome]: ...

    def start_image_input_preparation(
        self,
        assets: ImageTaskAssets,
        policy: ImageCapturePolicy,
        *,
        paths: ImageStoragePaths,
        resources: ImageFileOperationResources,
        deadline: MonotonicDeadline,
        cancellation: CancellationTokenProtocol,
        owner_observes_result: bool = False,
    ) -> asyncio.Task[ImageInputPreparationResult]: ...


class ImageOutputStagingProtocol(Protocol):
    def __call__(
        self,
        output: ImageProducedOutput,
        *,
        resources: ImageFileOperationResources,
        deadline: MonotonicDeadline,
        cancellation: CancellationTokenProtocol,
        owner_observes_result: bool = False,
    ) -> asyncio.Task[FileCommitReceipt]: ...


class ImageOutputPublicationProtocol(Protocol):
    def __call__(
        self,
        task_id: str,
        workspace: ImageWorkspaceBinding,
        output: ImageProducedArtifact,
        *,
        resources: ImageFileOperationResources,
        deadline: MonotonicDeadline,
        cancellation: CancellationTokenProtocol,
        recovery: FilePublicationRecovery = FilePublicationRecovery.NEW,
        recovery_deadline: MonotonicDeadline | None = None,
        owner_observes_result: bool = False,
    ) -> Awaitable[FileCommitReceipt]: ...


class ImageReceiptReadProtocol(Protocol):
    def __call__(
        self,
        receipt: FileCommitReceipt,
        *,
        resources: ImageFileOperationResources,
        maximum_bytes: int,
        deadline: MonotonicDeadline,
        cancellation: CancellationTokenProtocol,
        allow_matching_content: bool = False,
        owner_observes_result: bool = False,
    ) -> asyncio.Task[bytes]: ...


class RestoredImageOriginalProtocol(Protocol):
    async def __call__(
        self,
        receipt: FileCommitReceipt,
        *,
        pool: BoundedBlockingPool,
        deadline: MonotonicDeadline,
        cancellation: CancellationTokenProtocol,
    ) -> FileCommitReceipt: ...


class ImageReceiptCheckProtocol(Protocol):
    def __call__(
        self,
        receipt: FileCommitReceipt,
        *,
        resources: ImageFileOperationResources,
        deadline: MonotonicDeadline,
        cancellation: CancellationTokenProtocol,
    ) -> asyncio.Task[FileIdentity]: ...


class ImageWorkspaceCaptureProtocol(Protocol):
    async def __call__(
        self,
        scope: FileSystemRootScopeProtocol,
        reference: str,
        *,
        pool: BoundedBlockingPool,
        deadline: MonotonicDeadline,
        cancellation: CancellationTokenProtocol,
        expected: ImageWorkspaceBinding | None = None,
    ) -> ImageWorkspaceBinding: ...


class ImageWorkspacePreparationProtocol(Protocol):
    async def __call__(
        self,
        user: JSONDict,
        *,
        pool: BoundedBlockingPool,
        deadline: MonotonicDeadline,
        cancellation: CancellationTokenProtocol,
    ) -> ImagePreparedWorkspace: ...


class ImageAssetsLeaseProtocol(Protocol):
    def __call__(self) -> AbstractAsyncContextManager[None]: ...


class ImageInputCleanupProtocol(Protocol):
    async def __call__(
        self,
        assets: ImageTaskAssets,
        *,
        pool: BoundedBlockingPool,
        deadline: MonotonicDeadline,
        cancellation: CancellationTokenProtocol,
        retain_originals: frozenset[int] = frozenset(),
    ) -> ImageInputReleaseResult: ...


class ImagePrivateCleanupProtocol(Protocol):
    async def __call__(
        self,
        receipts: tuple[FileCommitReceipt, ...],
        released: frozenset[int],
        *,
        pool: BoundedBlockingPool,
        deadline: MonotonicDeadline,
        cancellation: CancellationTokenProtocol,
    ) -> ImagePrivateReleaseResult: ...


class StudioImageArtifactsProtocol(Protocol):
    async def read(
        self,
        task_id: str,
        index: int,
        *,
        context: RequestContext,
        timeout: float,
        maximum_bytes: int | None = None,
    ) -> StudioArtifactSnapshot: ...

    async def read_original(
        self, task_id: str, index: int, *, context: RequestContext, timeout: float
    ) -> tuple[bytes, str]: ...

    async def verify(self, task_id: str, *, context: RequestContext) -> JSONDict: ...

    async def verify_outputs(
        self, task_id: str, *, context: RequestContext, after_index: int | None, limit: int
    ) -> JSONDict: ...
