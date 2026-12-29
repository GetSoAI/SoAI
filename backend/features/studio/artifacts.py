"""SoAI - Authorized verified Studio artifact reads [backend/features/studio/artifacts.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio

from core.concurrency.cancellation import CancellationToken
from core.concurrency.deadlines import MonotonicDeadline, deadline_after
from core.errors.exceptions import (
    SoAIError,
)
from core.errors.public_projection import project_public_error
from core.files.commit_receipt import FilePublicationUncertainError
from core.runtime.request_context import RequestContext
from core.studio.account_access import STUDIO_ARTIFACT_ACTIONS, require_studio_request_actions
from core.studio.artifact_refresh import (
    StudioArtifactSnapshot,
    StudioOutputRefresh,
    StudioOutputRefreshOutcome,
    build_studio_verification_timeout,
    missing_artifact,
)
from core.studio.image_artifacts import ImagePublicationState
from core.studio.image_publication import (
    image_receipt_workspace_path,
    studio_image_download_filename,
)
from core.studio.output_count import require_studio_output_index
from core.tasks.identifiers import require_task_id
from core.timing.constants import INTERACTIVE_TIMEOUT_SEC, LOCAL_IO_TIMEOUT_SEC
from core.types.json import JSONDict
from core.users.user_id import require_strict_user_id
from core.validation.strict_numbers import require_finite_float_strict, require_positive_int_strict
from features.studio.artifact_authority import StudioArtifactAuthority
from features.studio.artifact_observation import verify_studio_saved_outputs
from features.studio.dependencies import StudioArtifactServiceDependencies

__all__ = ("StudioArtifactService",)


def _require_artifact_request_actions(context: RequestContext) -> None:
    if context.access_actions_resolved:
        require_studio_request_actions(context.access_actions, STUDIO_ARTIFACT_ACTIONS)


def _artifact_read_deadline(timeout: float) -> MonotonicDeadline:
    return deadline_after(
        require_finite_float_strict(timeout, error_message="Image read timeout must be finite.")
    )


class StudioArtifactService:
    def __init__(self, deps: StudioArtifactServiceDependencies) -> None:
        self._deps = deps
        self._authority = StudioArtifactAuthority(deps)

    async def read(
        self,
        task_id: str,
        index: int,
        *,
        context: RequestContext,
        timeout: float,
        maximum_bytes: int | None = None,
    ) -> StudioArtifactSnapshot:
        user_id = require_strict_user_id(context.user_id)
        task_id = require_task_id(
            task_id, error_message="Image artifact reads require a task identity."
        )
        require_studio_output_index(index, error_message="Image artifact index is invalid.")
        _require_artifact_request_actions(context)
        if maximum_bytes is not None:
            require_positive_int_strict(
                maximum_bytes, error_message="Image read limit must be positive."
            )
        cancellation = CancellationToken(context.cancellation_id, owner="studio-artifact-read")
        return await self._authority.run_owned(
            self._read(
                task_id,
                index,
                user_id,
                cancellation,
                _artifact_read_deadline(timeout),
                maximum_bytes,
            ),
            cancellation,
            name="studio-artifact-read",
            details={"task_id": task_id, "index": index},
        )

    async def read_original(
        self, task_id: str, index: int, *, context: RequestContext, timeout: float
    ) -> tuple[bytes, str]:
        user_id = require_strict_user_id(context.user_id)
        require_task_id(task_id, error_message="Studio original reads require a task identity.")
        require_studio_output_index(index, error_message="Studio original output index is invalid.")
        _require_artifact_request_actions(context)
        cancellation = CancellationToken(context.cancellation_id, owner="studio-original-read")
        return await self._authority.run_owned(
            self._authority.read_original(
                task_id,
                index,
                user_id,
                cancellation,
                _artifact_read_deadline(timeout),
            ),
            cancellation,
            name="studio-original-read",
            details={"task_id": task_id, "index": index},
        )

    async def verify(self, task_id: str, *, context: RequestContext) -> JSONDict:
        user_id = require_strict_user_id(context.user_id)
        task_id = require_task_id(
            task_id, error_message="Image artifact verification requires a task identity."
        )
        _require_artifact_request_actions(context)
        cancellation = CancellationToken(context.cancellation_id, owner="studio-artifact-verify")
        return await self._authority.run_owned(
            self._verify(
                task_id,
                user_id,
                cancellation,
                deadline_after(INTERACTIVE_TIMEOUT_SEC),
            ),
            cancellation,
            name="studio-artifact-verify",
            details={"task_id": task_id},
        )

    async def verify_outputs(
        self, task_id: str, *, context: RequestContext, after_index: int | None, limit: int
    ) -> JSONDict:
        user_id = require_strict_user_id(context.user_id)
        require_task_id(
            task_id, error_message="Image artifact verification requires a task identity."
        )
        _require_artifact_request_actions(context)
        cancellation = CancellationToken(context.cancellation_id, owner="studio-artifact-verify")
        return await self._authority.run_owned(
            self._verify(
                task_id,
                user_id,
                cancellation,
                after_index=after_index,
                limit=limit,
            ),
            cancellation,
            name="studio-artifact-verify",
            details={"task_id": task_id},
        )

    async def _read(
        self,
        task_id: str,
        index: int,
        user_id: int,
        cancellation: CancellationToken,
        deadline: MonotonicDeadline,
        maximum_bytes: int | None,
    ) -> StudioArtifactSnapshot:
        saved, image_bytes = await self._authority.read_saved_output(
            task_id,
            index,
            user_id,
            deadline,
            cancellation,
            maximum_bytes=maximum_bytes,
        )
        return StudioArtifactSnapshot(
            image_bytes,
            saved.output.content_type,
            image_receipt_workspace_path(saved.receipt),
            saved.receipt.sha256_hex,
            studio_image_download_filename(
                task_id, saved.owner.created_at_ms, saved.output.index, saved.output.content_type
            ),
        )

    async def _verify(
        self,
        task_id: str,
        user_id: int,
        cancellation: CancellationToken,
        deadline: MonotonicDeadline | None = None,
        *,
        after_index: int | None = None,
        limit: int | None = None,
    ) -> JSONDict:
        deadline = deadline if deadline is not None else deadline_after(INTERACTIVE_TIMEOUT_SEC)
        work_deadline = MonotonicDeadline(deadline.deadline_monotonic - LOCAL_IO_TIMEOUT_SEC)
        database = self._deps.database
        try:
            async with asyncio.timeout_at(work_deadline.deadline_monotonic):
                cancellation.raise_if_cancelled()
                if limit is None:
                    initial = await database.read_studio_verification_detail(user_id, task_id)
                    if isinstance(initial, dict):
                        return {**initial, "output_refresh": []}
                    selection = initial
                else:
                    selection = await database.read_studio_verification_page(
                        user_id, task_id, after_index=after_index, limit=limit
                    )
                await self._authority.require_current_workspace(
                    selection.owner.account,
                    selection.owner.workspace,
                    work_deadline,
                    cancellation,
                )
                publications = dict(selection.outputs)
                uncertain = {
                    index
                    for index, publication in publications.items()
                    if publication is ImagePublicationState.UNCERTAIN
                }
                reconciled: dict[int, StudioOutputRefresh] = {}
                if uncertain:
                    task = await self._deps.registry.get(task_id, force_refresh=True)
                    if task is None or task.user_id != user_id:
                        raise missing_artifact()
                    reconciled = await self._authority.reconcile_terminal_publications(
                        task, cancellation, indices=uncertain
                    )
        except TimeoutError as exception:
            raise build_studio_verification_timeout() from exception
        checked = await verify_studio_saved_outputs(
            self._deps, selection.owner, selection.saved, work_deadline, cancellation
        )
        results: list[StudioOutputRefresh] = []
        for index, publication in publications.items():
            if index in reconciled:
                results.append(reconciled[index])
            elif index in checked:
                results.append(checked[index])
            elif publication is ImagePublicationState.UNCERTAIN:
                results.append(
                    _unobserved(
                        index,
                        FilePublicationUncertainError("Image publication requires reconciliation."),
                        StudioOutputRefreshOutcome.NOT_STARTED,
                    )
                )
        try:
            async with asyncio.timeout_at(deadline.deadline_monotonic):
                if limit is None:
                    projection = await database.read_owned_studio(
                        user_id,
                        task_id,
                        verification=tuple(results),
                    )
                else:
                    projection = await database.read_owned_studio_outputs(
                        user_id,
                        task_id,
                        after_index=after_index,
                        limit=limit,
                        verified_page=selection,
                        refreshes=tuple(results),
                    )
        except TimeoutError as exception:
            raise build_studio_verification_timeout() from exception
        return projection


def _unobserved(
    index: int, failure: SoAIError, outcome: StudioOutputRefreshOutcome
) -> StudioOutputRefresh:
    return StudioOutputRefresh(index, outcome, project_public_error(failure))
