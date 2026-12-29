"""SoAI - Task state merge policy for cached and incoming tasks [backend/core/tasks/task_state_merge.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import dataclasses

from core.errors.exceptions import StateError, ValidationError
from core.files.conversion_lifecycle import (
    CONVERSION_PUBLICATION_STARTED,
    CONVERSION_STAGING_RETIRABLE,
    CONVERSION_STAGING_RETIRED,
)
from core.studio.task_metadata import (
    preserve_image_task_metadata,
    resolve_image_task_metadata,
)
from core.tasks.execution_budget import earliest_execution_budget
from core.tasks.image_orchestration_context import merge_image_orchestration_context
from core.tasks.image_terminal_state import (
    merge_image_terminal_timeout_context,
    select_image_terminal_owner,
)
from core.tasks.task import Task
from core.tasks.translation_orchestration import select_translation_orchestration_context
from core.tasks.type_catalog import TASK_OWNER_FILE_EXPLORER_CONVERT, TASK_TYPE_TEXT_TRANSLATION
from core.translation.admission import TRANSLATION_MANIFEST_KEY, TRANSLATION_SUBMISSION_KEY
from core.types.dict import freeze_json_dict

__all__ = ("merge_task_state",)


_CONVERSION_PROGRESS_ORDER = (
    None,
    CONVERSION_PUBLICATION_STARTED,
    CONVERSION_STAGING_RETIRABLE,
    CONVERSION_STAGING_RETIRED,
)


def merge_task_state(*, cached: Task | None, incoming: Task) -> Task:
    if cached is None:
        return incoming
    if cached.task_id != incoming.task_id:
        raise ValidationError("Cannot merge tasks with different task_id values.")
    if (
        cached.owner_id == incoming.owner_id == TASK_OWNER_FILE_EXPLORER_CONVERT
        and (cached.user_id, cached.task_type, cached.metadata.get("storage_call_id"))
        == (incoming.user_id, incoming.task_type, incoming.metadata.get("storage_call_id"))
        and cached.progress_details in _CONVERSION_PROGRESS_ORDER
        and incoming.progress_details in _CONVERSION_PROGRESS_ORDER
    ):
        cached_stage = (
            cached.status.is_terminal(),
            _CONVERSION_PROGRESS_ORDER.index(cached.progress_details),
        )
        incoming_stage = (
            incoming.status.is_terminal(),
            _CONVERSION_PROGRESS_ORDER.index(incoming.progress_details),
        )
        if incoming_stage > cached_stage:
            return _apply_non_persisted_fields(base=incoming, cached=cached)
        if incoming_stage < cached_stage:
            return cached
    if cached.task_type == TASK_TYPE_TEXT_TRANSLATION:
        if incoming.task_type != cached.task_type:
            raise StateError("Translation task identity cannot change its operation type.")
        metadata = dict(incoming.metadata)
        for field in (TRANSLATION_MANIFEST_KEY, TRANSLATION_SUBMISSION_KEY):
            if field in cached.metadata:
                if field in metadata and metadata[field] != cached.metadata[field]:
                    raise StateError("Translation task cannot replace its accepted metadata.")
                metadata[field] = cached.metadata[field]
        cancellation = tuple(
            timestamp
            for timestamp in (
                cached.cancellation_requested_at_ms,
                incoming.cancellation_requested_at_ms,
            )
            if timestamp is not None
        )
        incoming = dataclasses.replace(
            incoming,
            metadata=freeze_json_dict(metadata),
            cancellation_requested_at_ms=min(cancellation) if cancellation else None,
        )
        cached = dataclasses.replace(
            cached, cancellation_requested_at_ms=incoming.cancellation_requested_at_ms
        )
        if cached.status.is_terminal():
            return cached
        if incoming.status.is_terminal():
            return incoming
        current_context = cached.orchestration_context
        next_context = incoming.orchestration_context
        if current_context is not None and next_context is not None:
            selected = select_translation_orchestration_context(current_context, next_context)
            if selected.translation_checkpoint != next_context.translation_checkpoint:
                return cached
            if selected.translation_checkpoint != current_context.translation_checkpoint:
                return incoming
    terminal_owner = select_image_terminal_owner(cached, incoming)
    if terminal_owner is not None:
        return dataclasses.replace(
            terminal_owner,
            orchestration_context=merge_image_terminal_timeout_context(
                cached.orchestration_context, incoming.orchestration_context, terminal_owner
            ),
            reply_queue=terminal_owner.reply_queue or cached.reply_queue,
            metadata=resolve_image_task_metadata(
                cached.metadata, terminal_owner.metadata, None, None
            ),
        )
    cached_execution = (
        cached.orchestration_context.image_execution if cached.orchestration_context else None
    )
    incoming_execution = (
        incoming.orchestration_context.image_execution if incoming.orchestration_context else None
    )
    cached, incoming = _preserve_image_owned_state(cached, incoming)
    incoming_cancellation = incoming.cancellation_requested_at_ms
    cached_cancellation = cached.cancellation_requested_at_ms
    if incoming_cancellation is not None and (
        cached_cancellation is None or incoming_cancellation < cached_cancellation
    ):
        cached = dataclasses.replace(cached, cancellation_requested_at_ms=incoming_cancellation)
    if (
        cached_execution is not None
        and incoming_execution is not None
        and cached_execution.archived_outputs != incoming_execution.archived_outputs
    ):
        if incoming_execution.update_sequence <= cached_execution.update_sequence:
            return cached
        return dataclasses.replace(
            incoming,
            reply_queue=incoming.reply_queue or cached.reply_queue,
            cancellation_requested_at_ms=cached.cancellation_requested_at_ms,
        )
    cached_context = cached.orchestration_context
    incoming_context = incoming.orchestration_context
    if (
        incoming_context is not None
        and cached_context is not None
        and (incoming_context.execution_generation > cached_context.execution_generation)
    ):
        cached = cached.with_orchestration_context(incoming_context, mark_updated=False)
        cached_context = incoming_context
    if incoming_context is not None and incoming_context.execution_budget is not None:
        budget = earliest_execution_budget(
            cached_context.execution_budget if cached_context is not None else None,
            incoming_context.execution_budget,
        )
        if cached_context is None or budget != cached_context.execution_budget:
            cached = cached.with_orchestration_context(
                dataclasses.replace(
                    cached_context or incoming_context,
                    execution_budget=budget,
                ),
                mark_updated=False,
            )
    cached_terminal = cached.status.is_terminal()
    incoming_terminal = incoming.status.is_terminal()
    if cached_terminal and (not incoming_terminal):
        cached_context = cached.orchestration_context
        cached_event = cached_context.event if cached_context is not None else None
        if incoming.update_counter > cached.update_counter and cached_event is None:
            return _apply_non_persisted_fields(base=incoming, cached=cached)
        return cached
    cached_key = (int(cached.updated_at_ms), int(cached.update_counter))
    incoming_key = (int(incoming.updated_at_ms), int(incoming.update_counter))
    if incoming_key > cached_key:
        return _apply_non_persisted_fields(base=incoming, cached=cached)
    if incoming_key < cached_key:
        return cached
    if incoming_terminal and (not cached_terminal):
        return _apply_non_persisted_fields(base=incoming, cached=cached)
    return cached


def _preserve_image_owned_state(cached: Task, incoming: Task) -> tuple[Task, Task]:
    current_context = cached.orchestration_context
    incoming_context = incoming.orchestration_context
    current_execution = current_context.image_execution if current_context is not None else None
    incoming_execution = incoming_context.image_execution if incoming_context is not None else None
    if current_execution is None and incoming_execution is None:
        return cached, incoming
    selected_execution = current_execution or incoming_execution
    if current_context is not None and incoming_context is not None:
        merged = merge_image_orchestration_context(current_context, incoming_context)
        selected_execution = merged.image_execution
        incoming = incoming.with_orchestration_context(merged, mark_updated=False)
        if not cached.status.is_terminal():
            cached = cached.with_orchestration_context(
                merge_image_orchestration_context(merged, current_context), mark_updated=False
            )
    metadata = resolve_image_task_metadata(
        cached.metadata, incoming.metadata, current_execution, selected_execution
    )
    cached = dataclasses.replace(
        cached, metadata=preserve_image_task_metadata(metadata, cached.metadata)
    )
    incoming = dataclasses.replace(incoming, metadata=metadata)
    return cached, incoming


def _apply_non_persisted_fields(*, base: Task, cached: Task) -> Task:
    reply_queue = base.reply_queue if base.reply_queue is not None else cached.reply_queue
    base_context = base.orchestration_context
    cached_context = cached.orchestration_context
    orchestration_context = base_context if base_context is not None else cached_context
    if base_context is not None and cached_context is not None:
        if base_context.execution_generation < cached_context.execution_generation:
            base_context = cached_context
            orchestration_context = cached_context
        base_event = base_context.event
        cached_event = cached_context.event
        event = base_event if base_event is not None else cached_event
        budget = earliest_execution_budget(
            base_context.execution_budget,
            cached_context.execution_budget,
        )
        timeout_claim = base_context.execution_timeout_claim
        cached_claim = cached_context.execution_timeout_claim
        if cached_claim is not None and (timeout_claim is None or cached_claim.delivery_started):
            timeout_claim = cached_claim
        if (
            event is not base_event
            or budget != base_context.execution_budget
            or timeout_claim != base_context.execution_timeout_claim
        ):
            orchestration_context = dataclasses.replace(
                base_context,
                event=event,
                execution_budget=budget,
                execution_timeout_claim=timeout_claim,
            )
    return dataclasses.replace(
        base,
        reply_queue=reply_queue,
        orchestration_context=orchestration_context,
        cancellation_requested_at_ms=cached.cancellation_requested_at_ms,
    )
