"""SoAI - Replay-first durable Studio submissions [backend/features/studio/submission.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from core.concurrency.cancellation import CancellationToken
from core.concurrency.cancellation_cleanup import uncancel_then_cleanup, wait_for_task_completion
from core.errors.exceptions import ServiceUnavailableError, SoAITimeoutError, ValidationError
from core.runtime.request_context import RequestContext
from core.runtime.shutdown_errors import SERVER_SHUTTING_DOWN_MESSAGE, ServerShuttingDownError
from core.runtime.soai_identifiers import create_prefixed_hex_id
from core.studio.account_access import (
    resolve_studio_account_access,
    resolve_studio_request_access,
    studio_admission_requires_file_read,
)
from core.studio.image_tool_capability import StudioImageToolCapability
from core.studio.inference_admission import StudioInferenceAdmissionResult
from core.studio.operation_deadline import ImageOperationDeadline
from core.studio.operation_policy import (
    resolve_image_admission_deadline,
    resolve_image_execution_duration_ms,
)
from core.studio.recipe_provenance import decode_studio_request, require_studio_tool_origin
from core.studio.resource_budget import ImageResourceBudget
from core.studio.submission import StudioSubmissionRecord, studio_request_fingerprint
from core.tasks.asyncio_task_spawner import spawn_tracked_task
from core.tasks.cancellation_ids import build_child_cancellation_id
from core.timing.epoch import epoch_ms
from core.tool_calls.current_tool_call import CurrentToolCallIdentity
from core.types.json import JSONDict, JSONValue
from core.users.user_id import require_strict_user_id
from core.validation.strict_numbers import require_positive_int_strict
from features.studio.dependencies import StudioSubmissionServiceDependencies
from features.studio.submission_acceptance import accept_new_studio_submission
from features.studio.submission_inputs import build_studio_admission_request
from features.studio.submission_preparation import StudioSubmissionContext
from features.studio.submission_settlement import (
    build_studio_acceptance_deadline_error,
    settle_studio_submission_cancellation,
)

if TYPE_CHECKING:
    from core.studio.original_edit_delivery import OriginalEditDelivery
    from core.studio.submission import StudioSubmissionNamespace
    from core.studio.tool_intent import StudioConversationLineage

__all__ = ("StudioSubmissionService",)


class StudioSubmissionService:
    def __init__(self, deps: StudioSubmissionServiceDependencies) -> None:
        self._deps = deps

    async def context(self) -> JSONDict:
        runtime_id = await self.current_runtime_id()
        catalog = await self._deps.orchestration.planner.project_studio_image_candidates()
        resources = ImageResourceBudget.from_config(self._deps.config)
        return {
            **catalog,
            "runtime_id": runtime_id,
            "maximum_output_pixels": resources.maximum_pixels,
        }

    async def current_runtime_id(self) -> str:
        runtime = await self._deps.runtime_instance()
        if runtime is None:
            raise ServiceUnavailableError(
                "The server image context is unavailable. Retry after startup."
            )
        return runtime.runtime_id

    async def image_tool_capabilities(self, user_id: int) -> tuple[StudioImageToolCapability, ...]:
        await self._deps.catalog.require_studio_catalog_access(user_id)
        capabilities = (
            await self._deps.orchestration.planner.resolve_studio_image_tool_capabilities()
        )
        await self._deps.catalog.require_studio_catalog_access(user_id)
        return capabilities

    async def infer_conversation_source(
        self, lineage: StudioConversationLineage, workspace_path: str
    ) -> JSONDict | None:
        return await self._deps.tasks.infer_studio_conversation_source(lineage, workspace_path)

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
    ) -> StudioInferenceAdmissionResult:
        user_id = require_strict_user_id(context.user_id)
        budget = (
            admission_deadline.restore_execution_budget(now_ms=epoch_ms())
            if namespace == "studio_follow_up" and admission_deadline is not None
            else None
        )
        preflight_timeout = asyncio.timeout_at(
            budget.deadline.deadline_monotonic if budget else None
        )
        try:
            async with preflight_timeout:
                user, settings = await self._deps.account_policy(user_id)
                if user is None:
                    resolve_studio_account_access(None, settings, read_inputs=False)
                requested, provenance_references, total_count, delivery_encoding = (
                    decode_studio_request(request, namespace=namespace)
                )
                if original_delivery is not None:
                    if namespace != "studio_tool":
                        raise ValidationError("Original edit resolution requires a Studio tool.")
                    original_delivery.require_pending(requested)
                require_studio_tool_origin(
                    tool_call_identity,
                    user_id=user_id,
                    namespace=namespace,
                    operation=requested.operation,
                )
                current_user = resolve_studio_request_access(
                    user,
                    settings,
                    context.access_actions if context.access_actions_resolved else None,
                    read_inputs=studio_admission_requires_file_read(requested),
                )
                submission = StudioSubmissionRecord(
                    request_id,
                    studio_request_fingerprint(
                        requested,
                        provenance_references,
                        total_count=total_count,
                        delivery_encoding=delivery_encoding,
                        original_delivery=original_delivery,
                    ),
                    runtime_id,
                    namespace,
                )
                existing = await self._deps.admissions.lookup_studio_submission(user_id, submission)
        except TimeoutError as exception:
            if not preflight_timeout.expired():
                raise
            raise build_studio_acceptance_deadline_error(exception) from exception
        if existing is not None:
            return existing
        submission.validate_new_identity(epoch_ms())
        if namespace != "studio" and admission_deadline is None:
            raise ValidationError("Internal Studio submissions require their persisted deadline.")
        if (
            self._deps.orchestration.shutdown_event.is_set()
            or self._deps.orchestration.quiescent_event.is_set()
        ):
            raise ServerShuttingDownError(SERVER_SHUTTING_DOWN_MESSAGE)
        deadline = admission_deadline or resolve_image_admission_deadline(self._deps.config)
        execution_duration_ms = (
            resolve_image_execution_duration_ms(self._deps.config)
            if tool_execution_duration_ms is None
            else require_positive_int_strict(
                tool_execution_duration_ms,
                error_message="Image execution allowance must be positive.",
            )
        )
        if budget is None:
            budget = deadline.restore_execution_budget(now_ms=epoch_ms())
        task_id = submission.task_id(user_id)
        cancellation_id = (
            build_child_cancellation_id(context.cancellation_id, task_id)
            if namespace == "studio_tool"
            else create_prefixed_hex_id("studio-admission")
        )
        payload = build_studio_admission_request(
            requested,
            context,
            task_id=task_id,
            cancellation_id=cancellation_id,
            total_count=total_count,
            original_delivery=original_delivery,
        )
        cancellation = CancellationToken(cancellation_id, owner="studio.submission")
        owner = spawn_tracked_task(
            accept_new_studio_submission(
                self._deps,
                StudioSubmissionContext(
                    admission=payload,
                    requested=requested,
                    user=current_user,
                    submission=submission,
                    deadline=deadline,
                    budget=budget,
                    cancellation=cancellation,
                    provenance_references=provenance_references,
                    tool_call_identity=tool_call_identity,
                    execution_duration_ms=execution_duration_ms,
                    delivery_encoding=delivery_encoding,
                    original_delivery=original_delivery,
                ),
            ),
            name=f"studio-submission-{request_id}",
            cancellation_binder=self._deps.cancellation_binder,
            cancellation_id=cancellation_id,
            owner="studio.submission",
            metadata={"user_id": user_id, "request_id": request_id},
            finalizer_tracker=self._deps.finalizers,
            owner_observes_result=True,
        )
        try:
            return await asyncio.wait_for(
                asyncio.shield(owner), timeout=budget.deadline.remaining_seconds()
            )
        except (asyncio.CancelledError, TimeoutError, SoAITimeoutError) as exception:
            deadline_expired = not isinstance(exception, asyncio.CancelledError)
            if deadline_expired or namespace in {"studio_tool", "studio_follow_up"}:
                cancellation.cancel(
                    "Studio acceptance deadline expired."
                    if deadline_expired
                    else "Studio admission cancelled."
                )
                owner.cancel()
            if namespace == "studio_tool":
                await uncancel_then_cleanup(
                    settle_studio_submission_cancellation(
                        self._deps, owner, cancellation_id, deadline_expired=deadline_expired
                    ),
                    retain_resources_until_complete=True,
                )
            if namespace == "studio_follow_up":
                await wait_for_task_completion(owner, retain_resources_until_complete=True)
                if not owner.cancelled():
                    owner.exception()
            if not deadline_expired:
                raise
            raise build_studio_acceptance_deadline_error(exception) from exception
