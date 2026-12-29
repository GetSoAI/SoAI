"""SoAI - Studio persistence and deletion protocols [backend/core/studio/protocols_storage.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING, Literal, Protocol

from core.files.commit_receipt import FileCommitReceipt
from core.studio.image_execution import ImageExecutionRecord
from core.studio.submission import StudioSubmissionRecord

if TYPE_CHECKING:
    from core.concurrency.bounded_blocking import BoundedBlockingPool
    from core.concurrency.deadlines import MonotonicDeadline
    from core.concurrency.protocols import CancellationTokenProtocol
    from core.events.types_file_explorer import FileSystemChangedEvent
    from core.media.image_contracts import ImageRequest
    from core.studio.artifact_refresh import (
        StudioArtifactObservation,
        StudioArtifactObservationsWrite,
        StudioComparisonSource,
        StudioOutputRefresh,
        StudioSavedOutput,
        StudioVerificationPage,
    )
    from core.studio.deletion import StudioDeletionRequest
    from core.studio.deletion_journal import StudioRemovalEntry
    from core.studio.deletion_work import (
        StudioDeletionPurge,
        StudioDeletionReceipt,
        StudioDeletionWork,
    )
    from core.studio.follow_up_upscale import StudioFollowUpState
    from core.studio.history_filters import StudioHistoryFilters
    from core.studio.inference_admission import (
        StudioInferenceAdmissionRequest,
        StudioInferenceAdmissionResult,
    )
    from core.studio.input_assets import ImageTaskAssets
    from core.studio.submission import StudioFollowUpSource
    from core.studio.tool_intent import StudioConversationLineage
    from core.tasks.admission_authority import TaskAdmissionAuthority
    from core.types.json import JSONDict, JSONValue

__all__ = (
    "DatabaseStudioDeletionsProtocol",
    "StudioImageAccountTasksProtocol",
    "StudioAdmissionPersistenceProtocol",
    "StudioImageArtifactPersistenceProtocol",
    "StudioCatalogPersistenceProtocol",
    "StudioCreationDeletionProtocol",
    "StudioDeletionEvidenceSettlementProtocol",
    "StudioFollowUpTasksProtocol",
    "StudioRemovalAnnouncementProtocol",
    "StudioSubmissionAccountPolicyProtocol",
    "StudioSubmissionTasksProtocol",
    "StudioWorkflowPersistenceProtocol",
    "StudioToolFollowUpPersistenceProtocol",
    "StudioWorkspaceRemovalProtocol",
)


class StudioAdmissionPersistenceProtocol(Protocol):
    async def image_input_assets_are_adopted(self, assets: ImageTaskAssets) -> bool: ...

    async def private_image_receipts_are_adopted(
        self, receipts: tuple[FileCommitReceipt, ...]
    ) -> bool: ...

    async def lookup_studio_submission(
        self, user_id: int, submission: StudioSubmissionRecord
    ) -> StudioInferenceAdmissionResult | None: ...

    async def accept_studio_inference_task(
        self,
        request: StudioInferenceAdmissionRequest,
        authority: TaskAdmissionAuthority,
    ) -> StudioInferenceAdmissionResult: ...


class DatabaseStudioDeletionsProtocol(Protocol):
    async def admit(
        self, user_id: int, request: StudioDeletionRequest
    ) -> StudioDeletionReceipt: ...

    async def read_receipt(self, user_id: int, request_id: str) -> JSONDict: ...

    async def read_work(self, request_id: str) -> StudioDeletionWork | None: ...

    async def begin_cancelling(self, request_id: str, task_id: str) -> bool: ...

    async def begin_cleaning(self, request_id: str, task_id: str) -> bool: ...

    async def checkpoint_removal(
        self,
        request_id: str,
        task_id: str,
        expected: StudioRemovalEntry,
        updated: StudioRemovalEntry,
    ) -> bool: ...

    async def fail_target(self, request_id: str, task_id: str, error: JSONDict) -> bool: ...

    async def purge_target(self, request_id: str, task_id: str) -> StudioDeletionPurge: ...

    async def advance_source_invalidations(
        self, user_id: int, task_id: str, after_task_id: str
    ) -> None: ...

    async def continue_work(
        self,
        request_id: str,
        expected_step: int,
        *,
        after_task_id: str | None = None,
        sweep_progressed: bool = False,
        defer: bool = False,
    ) -> None: ...

    async def require_removal_authority(self, user_id: int, task_id: str) -> None: ...

    async def read_retained_removals(self, task_id: str) -> tuple[StudioRemovalEntry, ...]: ...

    async def read_account_evidence(self, task_id: str) -> StudioRemovalEntry | None: ...

    async def settle_account_evidence(
        self, task_id: str, expected: StudioRemovalEntry | None, updated: StudioRemovalEntry | None
    ) -> bool: ...


class StudioCreationDeletionProtocol(Protocol):
    async def request(self, user_id: int, payload: JSONDict) -> StudioDeletionReceipt: ...

    async def status(self, user_id: int, request_id: str) -> JSONDict: ...


class StudioDeletionEvidenceSettlementProtocol(Protocol):
    async def __call__(self, task_id: str) -> bool: ...


class StudioRemovalAnnouncementProtocol(Protocol):
    async def __call__(self, event: FileSystemChangedEvent) -> None: ...


class StudioWorkspaceRemovalProtocol(Protocol):
    async def __call__(
        self,
        entry: StudioRemovalEntry,
        *,
        authorize_new_mutation: bool,
        pool: BoundedBlockingPool,
        deadline: MonotonicDeadline,
        cancellation: CancellationTokenProtocol,
    ) -> StudioRemovalEntry: ...


class StudioCatalogPersistenceProtocol(Protocol):
    async def read_owned_studio(self, user_id: int, task_id: str) -> JSONDict: ...

    async def require_studio_catalog_access(self, user_id: int) -> None: ...

    async def list_owned_studio(
        self,
        user_id: int,
        *,
        limit: int = 20,
        cursor: str | None = None,
        query: str | None = None,
        hide_upscaled_originals: bool = False,
        filters: StudioHistoryFilters | None = None,
    ) -> JSONDict: ...

    async def search_owned_studio(self, user_id: int, query: str, limit: int) -> list[JSONDict]: ...

    async def rename_owned_studio(
        self, user_id: int, task_id: str, title: JSONValue, expected_revision: JSONValue
    ) -> JSONDict: ...

    async def edit_owned_studio_titles(self, user_id: int, payload: JSONDict) -> JSONDict: ...


class StudioImageArtifactPersistenceProtocol(Protocol):
    async def read_owned_studio(
        self,
        user_id: int,
        task_id: str,
        *,
        verification: tuple[StudioOutputRefresh, ...] | None = None,
    ) -> JSONDict: ...

    async def read_studio_verification_detail(
        self, user_id: int, task_id: str
    ) -> StudioVerificationPage | JSONDict: ...

    async def read_owned_studio_outputs(
        self,
        user_id: int,
        task_id: str,
        *,
        after_index: int | None = None,
        limit: int = 20,
        verified_page: StudioVerificationPage | None = None,
        refreshes: tuple[StudioOutputRefresh, ...] = (),
    ) -> JSONDict: ...

    async def read_owned_studio_original(
        self, user_id: int, task_id: str, index: int
    ) -> StudioComparisonSource: ...

    async def read_owned_studio_artifact(
        self,
        user_id: int,
        task_id: str,
        index: int,
    ) -> StudioSavedOutput | None: ...

    async def read_studio_verification_page(
        self, user_id: int, task_id: str, *, after_index: int | None, limit: int
    ) -> StudioVerificationPage: ...

    async def record_studio_artifact_observations(
        self,
        task_id: str,
        user_id: int,
        tracking_id: str,
        expected: ImageExecutionRecord,
        observations: tuple[StudioArtifactObservation, ...],
        deadline: MonotonicDeadline | None,
    ) -> StudioArtifactObservationsWrite: ...


class StudioSubmissionAccountPolicyProtocol(Protocol):
    async def __call__(self, user_id: int, /) -> tuple[JSONDict | None, JSONValue]: ...


class StudioSubmissionTasksProtocol(Protocol):
    async def resolve_studio_recipe_provenance(
        self, user_id: int, requested: ImageRequest, references: JSONDict
    ) -> JSONDict: ...

    async def infer_studio_conversation_source(
        self, lineage: StudioConversationLineage, workspace_path: str
    ) -> JSONDict | None: ...


class StudioImageAccountTasksProtocol(Protocol):
    async def enqueue_orphaned_studio_cleanup(self) -> int: ...

    async def continue_deleted_account_studio_cleanup(
        self, user_id: int, after_task_id: str, event_id: str, timestamp_unix: float
    ) -> None: ...

    async def list_deleted_account_studio_tasks(
        self, user_id: int, *, after_task_id: str = ""
    ) -> list[str]: ...

    async def purge_deleted_account_studio_task(
        self, user_id: int, task_id: str
    ) -> StudioDeletionPurge: ...


class StudioFollowUpTasksProtocol(Protocol):
    async def read_studio_follow_up_source(
        self, task_id: str, index: int
    ) -> StudioFollowUpSource | None: ...

    async def settle_studio_follow_up(
        self,
        task_id: str,
        output_index: int,
        state: Literal["admitted", "failed", "cancelled"] | None,
        *,
        child_task_id: str | None = None,
        error: JSONDict | None = None,
    ) -> bool: ...


class StudioToolFollowUpPersistenceProtocol(Protocol):
    async def read_studio_tool_follow_up(
        self, user_id: int, task_id: str
    ) -> StudioFollowUpState | None: ...

    async def cancel_studio_tool_follow_up(self, user_id: int, task_id: str) -> str | None: ...


class StudioWorkflowPersistenceProtocol(
    StudioSubmissionTasksProtocol,
    StudioImageAccountTasksProtocol,
    StudioFollowUpTasksProtocol,
    StudioToolFollowUpPersistenceProtocol,
    Protocol,
): ...
