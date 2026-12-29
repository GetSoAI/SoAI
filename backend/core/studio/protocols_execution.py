"""SoAI - Image execution persistence protocol [backend/core/studio/protocols_execution.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from core.files.commit_receipt import FileCommitReceipt
    from core.orchestrator.request_priority import RequestPriorityAssignment
    from core.studio.image_artifacts import ImageArtifactOutcome, ImageProducedArtifact
    from core.studio.image_attempt_authority import ImageAttemptAuthority
    from core.studio.image_execution import ImageExecutionRecord
    from core.studio.image_execution_snapshot import ImageExecutionSnapshot
    from core.studio.image_non_execution import ImageNonExecutionProof
    from core.studio.image_terminal_result import ImageTerminalResult

__all__ = ("ImageExecutionPersistenceProtocol",)


class ImageExecutionPersistenceProtocol(Protocol):
    async def begin_image_execution(
        self, task_id: str, tracking_id: str, expected: ImageExecutionRecord
    ) -> ImageExecutionRecord | None: ...

    async def advance_studio_output(
        self,
        task_id: str,
        tracking_id: str,
        expected: ImageExecutionRecord,
        priority: RequestPriorityAssignment,
    ) -> bool: ...

    async def can_reclaim_deleted_studio_original(self, user_id: int, task_id: str) -> bool: ...

    async def record_image_terminal_settlement(
        self,
        task_id: str,
        expected: ImageTerminalResult,
        settled: ImageTerminalResult,
        *,
        reclaim_deleted_original: bool = False,
    ) -> ImageTerminalResult | None: ...

    async def begin_image_publication(
        self,
        task_id: str,
        tracking_id: str,
        expected: ImageExecutionRecord,
        index: int,
        *,
        recovering: bool = False,
    ) -> ImageExecutionRecord | None: ...

    async def record_image_publication(
        self,
        task_id: str,
        tracking_id: str,
        expected: ImageExecutionRecord,
        index: int,
        receipt: FileCommitReceipt | None,
    ) -> ImageExecutionRecord | None: ...

    async def stage_image_output(
        self,
        task_id: str,
        tracking_id: str,
        expected: ImageExecutionRecord,
        output: ImageProducedArtifact,
    ) -> ImageExecutionRecord | None: ...

    async def complete_image_output_staging(
        self,
        task_id: str,
        tracking_id: str,
        expected: ImageExecutionRecord,
        outcomes: tuple[ImageArtifactOutcome, ...],
    ) -> ImageExecutionRecord | None: ...

    async def begin_image_attempt(
        self,
        task_id: str,
        tracking_id: str,
        expected: ImageExecutionRecord,
        *,
        runtime_snapshot: ImageExecutionSnapshot,
        attempt_authority: ImageAttemptAuthority | None = None,
    ) -> ImageExecutionRecord | None: ...

    async def confirm_image_non_execution(
        self, task_id: str, tracking_id: str, proof: ImageNonExecutionProof
    ) -> ImageExecutionRecord | None: ...
