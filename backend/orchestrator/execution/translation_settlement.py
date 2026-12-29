"""SoAI - Translation continuation and terminal settlement after execution cleanup [backend/orchestrator/execution/translation_settlement.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import replace

from core.concurrency.cancellation_cleanup import uncancel_then_cleanup
from core.concurrency.context import create_system_cancellation_id
from core.errors.error_types import ErrorType
from core.errors.exceptions import SecurityError, StateError, ValidationError
from core.runtime.soai_identifiers import create_prefixed_hex_id
from core.tasks.asyncio_task_spawner import spawn_tracked_task
from core.tasks.enums import TaskStatus
from core.tasks.errors import TaskFinalizationPersistenceError
from core.tasks.orchestration_authority import is_current_translation_invocation
from core.tasks.orchestration_context import OrchestrationContext
from core.tasks.task import Task
from core.translation.admission import TRANSLATION_MANIFEST_KEY
from core.translation.checkpoint import TranslationCaptureType, TranslationCheckpoint
from core.translation.execution_contract import select_translation_batch
from core.translation.lifecycle import TranslationCheckpointWrite
from core.translation.manifest import TranslationManifest
from core.translation.recovery import TRANSLATION_INTERRUPTED_MESSAGE
from orchestrator.execution.internal_protocols import OutcomeManagerProtocol
from orchestrator.execution.invocation_outcome import TranslationInvocationResult
from orchestrator.execution.translation_dependencies import TranslationExecutionDependencies
from orchestrator.requeue_ownership import release_task_execution_ownership

__all__ = ("settle_translation_invocation",)


async def settle_translation_invocation(
    deps: TranslationExecutionDependencies,
    outcomes: OutcomeManagerProtocol,
    outcome: TranslationInvocationResult,
    *,
    cleanup_complete: bool = True,
) -> None:
    task = await deps.registry.get(outcome.task.task_id, force_refresh=True)
    if (
        task is None
        or task.status.is_terminal()
        or not is_current_translation_invocation(outcome.task, task)
    ):
        return
    context = task.require_orchestration_context()
    if context.event is None:
        previous_event = outcome.task.require_orchestration_context().event
        if previous_event is not None:
            context = replace(context, event=previous_event)
            task = task.with_orchestration_context(context)
            await deps.registry.update_task_cache(task)

    checkpoint = context.translation_checkpoint
    if checkpoint is None:
        raise StateError("Translation settlement lost its captured checkpoint.")
    if task.cancellation_requested_at_ms is not None or outcome.cancelled:
        await outcomes.cancel_task(task, "Translation cancelled.")
        return
    manifest = TranslationManifest.from_dict(task.metadata.get(TRANSLATION_MANIFEST_KEY))
    if not cleanup_complete:
        await outcomes.fail_task(
            task,
            "Translation cleanup could not confirm termination. Review completed segments before submitting again.",
            allow_failover=False,
            error_type=ErrorType.SERVICE_UNAVAILABLE,
            reason_is_public=True,
        )
        return
    next_checkpoint = checkpoint.continue_after_cleanup(batch_count=len(manifest.batches))
    if next_checkpoint is not None:
        try:
            committed = await _continue_translation(deps, task, manifest, next_checkpoint)
        except (SecurityError, ValidationError) as exception:
            await outcomes.fail_task(
                task,
                str(exception),
                allow_failover=False,
                error_type=(
                    ErrorType.FORBIDDEN
                    if isinstance(exception, SecurityError)
                    else ErrorType.INVALID_REQUEST
                ),
                reason_is_public=True,
            )
            return
        if not committed:
            refreshed = await deps.registry.get(task.task_id, force_refresh=True)
            if refreshed is not None and not refreshed.status.is_terminal():
                if refreshed.cancellation_requested_at_ms is not None:
                    await outcomes.cancel_task(
                        refreshed, "Translation cancelled before continuation."
                    )
                elif is_current_translation_invocation(task, refreshed):
                    raise StateError("Translation continuation lost its checkpoint authority.")
        return
    if checkpoint.capture is TranslationCaptureType.VALIDATED:
        try:
            await outcomes.succeed_task(task, result={})
        except TaskFinalizationPersistenceError:
            refreshed = await deps.registry.get(task.task_id, force_refresh=True)
            if refreshed is None or refreshed.status.is_terminal():
                return
            if refreshed.cancellation_requested_at_ms is None:
                raise
            await outcomes.cancel_task(refreshed, "Translation cancelled before completion.")
        except (SecurityError, ValidationError) as exception:
            await outcomes.fail_task(
                task,
                str(exception),
                allow_failover=False,
                error_type=(
                    ErrorType.FORBIDDEN
                    if isinstance(exception, SecurityError)
                    else ErrorType.INVALID_REQUEST
                ),
                reason_is_public=True,
            )
    else:
        await outcomes.fail_task(
            task,
            outcome.failure_message
            or (
                TRANSLATION_INTERRUPTED_MESSAGE
                if checkpoint.may_have_executed
                else "The translator returned an invalid translation response."
            ),
            allow_failover=False,
            error_type=ErrorType.INVALID_REQUEST,
            reason_is_public=True,
        )


async def _continue_translation(
    deps: TranslationExecutionDependencies,
    task: Task,
    manifest: TranslationManifest,
    checkpoint: TranslationCheckpoint,
) -> bool:
    task = await release_task_execution_ownership(
        deps.queue,
        deps.registry,
        task,
        close_priority_cycle=True,
        close_plugin_cycle=False,
    )
    context = task.require_orchestration_context()
    expected = context.translation_checkpoint
    event = context.event
    if expected is None:
        raise StateError("Translation continuation lost its current invocation.")
    payload = deps.preparation.build_payload(
        manifest,
        select_translation_batch(manifest, checkpoint),
        repair=checkpoint.repair_requested,
        omit_reasoning_effort=checkpoint.omit_reasoning_effort,
    )
    priority = await deps.queue.assign_request_priority(payload)
    priority = replace(priority, priority=context.priority_assignment.priority)
    next_context = replace(
        context,
        translation_checkpoint=checkpoint,
        execution_generation=checkpoint.generation,
        tracking_id=create_prefixed_hex_id("translation"),
        request_payload=payload,
        event=replace(event, payload=payload) if event is not None else None,
        priority_assignment=priority,
        execution_budget=None,
        is_requeued=True,
        delivery_in_progress=False,
        delivery_version=0,
        streaming_started=False,
        execution_timeout_claim=None,
        prompt_slot_active=False,
        prompt_slot_generation=None,
    )
    operation = spawn_tracked_task(
        _commit_translation_continuation(
            deps,
            task,
            next_context,
            TranslationCheckpointWrite(
                task.task_id,
                context.tracking_id,
                expected,
                checkpoint,
                next_context.to_persistable_dict(),
                round(priority.priority_order * 1000),
            ),
        ),
        name="translation-continuation-commit",
        cancellation_binder=deps.cancellation_binder,
        cancellation_id=create_system_cancellation_id("translation-continuation-commit"),
        owner="translation-continuation-commit",
        finalizer_tracker=deps.finalizers,
        owner_observes_result=True,
    )
    return await uncancel_then_cleanup(
        operation, retain_resources_until_complete=True, propagate_cancellation=True
    )


async def _commit_translation_continuation(
    deps: TranslationExecutionDependencies,
    task: Task,
    next_context: OrchestrationContext,
    request: TranslationCheckpointWrite,
) -> bool:
    committed = await deps.registry.database_tasks.write_translation_checkpoint(request)
    if committed:
        refreshed = replace(task.with_orchestration_context(next_context), status=TaskStatus.QUEUED)
        await deps.registry.update_task_cache(refreshed)
        deps.queue.notify_durable_queue_wakeup()
    return committed
