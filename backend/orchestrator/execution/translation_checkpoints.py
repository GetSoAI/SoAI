"""SoAI - Retained translation checkpoint and active-owner settlement [backend/orchestrator/execution/translation_checkpoints.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import replace

from core.concurrency.cancellation_cleanup import uncancel_then_cleanup
from core.concurrency.context import create_system_cancellation_id
from core.errors.exceptions import ConcurrencyError, StateError
from core.models.model_context import ModelContext
from core.openai.reasoning_effort_sanitization import without_saved_reasoning_effort
from core.tasks.asyncio_task_spawner import spawn_tracked_task
from core.tasks.task import Task
from core.timing.epoch import epoch_ms
from core.translation.admission import TRANSLATION_MANIFEST_KEY
from core.translation.checkpoint import TranslationCheckpoint
from core.translation.execution_contract import select_translation_batch
from core.translation.lifecycle import TranslationCheckpointWrite
from core.translation.manifest import TranslationManifest
from core.types.dict import freeze_json_dict
from core.types.json import JSONDict
from core.validation.strict_numbers import coerce_optional_non_negative_int_strict
from orchestrator.execution.translation_dependencies import TranslationExecutionDependencies

__all__ = (
    "authorize_translation_invocation",
    "persist_translation_checkpoint",
    "translation_dispatch_model_context",
)


def translation_dispatch_model_context(task: Task, context: ModelContext) -> ModelContext:
    checkpoint = task.require_orchestration_context().translation_checkpoint
    if checkpoint is None:
        raise StateError("Translation dispatch lost its accepted checkpoint.")
    parameters = without_saved_reasoning_effort(context.parameters)
    return replace(
        context,
        parameters=parameters,
        reasoning_effort_omitted=checkpoint.omit_reasoning_effort,
    )


async def persist_translation_checkpoint(
    deps: TranslationExecutionDependencies, task: Task, checkpoint: TranslationCheckpoint
) -> Task:
    writer = spawn_tracked_task(
        _write_translation_checkpoint(deps, task, checkpoint),
        name="translation-checkpoint-settlement",
        cancellation_binder=deps.cancellation_binder,
        cancellation_id=create_system_cancellation_id("translation-checkpoint-settlement"),
        owner="translation-checkpoint-settlement",
        finalizer_tracker=deps.finalizers,
        owner_observes_result=True,
    )
    return await uncancel_then_cleanup(
        writer, retain_resources_until_complete=True, propagate_cancellation=True
    )


async def _write_translation_checkpoint(
    deps: TranslationExecutionDependencies, task: Task, checkpoint: TranslationCheckpoint
) -> Task:
    context = task.require_orchestration_context()
    expected = context.translation_checkpoint
    if expected is None:
        raise StateError("Translation execution lost its accepted checkpoint.")
    committed = await deps.registry.database_tasks.write_translation_checkpoint(
        TranslationCheckpointWrite(
            task.task_id,
            context.tracking_id,
            expected,
            checkpoint,
            prompt_tokens=coerce_optional_non_negative_int_strict(
                task.metadata.get("prompt_tokens")
            ),
        )
    )
    if not committed:
        raise ConcurrencyError("The translation invocation lost its execution authority.")
    updated = task.with_orchestration_context(replace(context, translation_checkpoint=checkpoint))
    await deps.registry.update_task_cache(updated)
    await deps.queue.tracking.update_task(updated, existing_only=True)
    await deps.active_inferences.update_expected_task(updated)
    return updated


async def authorize_translation_invocation(
    deps: TranslationExecutionDependencies,
    task: Task,
    *,
    payload: JSONDict,
    context: ModelContext,
    dispatch_context: ModelContext,
    role_policy: str,
    responses: bool,
) -> Task:
    checkpoint = task.require_orchestration_context().translation_checkpoint
    if checkpoint is None:
        raise StateError("Translation invocation lost its accepted checkpoint.")
    manifest = TranslationManifest.from_dict(task.metadata.get(TRANSLATION_MANIFEST_KEY))
    tokens = await deps.preparation.validate_invocation(
        manifest,
        select_translation_batch(manifest, checkpoint),
        repair=checkpoint.repair_requested,
        payload=payload,
        context=context,
        dispatch_context=dispatch_context,
        role_policy=role_policy,
        responses=responses,
        omit_reasoning_effort=checkpoint.omit_reasoning_effort,
    )
    task = replace(task, metadata=freeze_json_dict({**task.metadata, "prompt_tokens": tokens}))
    return await persist_translation_checkpoint(deps, task, checkpoint.claim(epoch_ms()))
