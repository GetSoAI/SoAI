"""SoAI - Durable translation orchestration context ordering [backend/core/tasks/translation_orchestration.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.errors.exceptions import StateError
from core.tasks.orchestration_context import OrchestrationContext
from core.translation.execution_contract import select_translation_checkpoint

__all__ = ("select_translation_orchestration_context",)


def select_translation_orchestration_context(
    current: OrchestrationContext, incoming: OrchestrationContext
) -> OrchestrationContext:
    stored = current.translation_checkpoint
    proposed = incoming.translation_checkpoint
    if stored is None:
        return incoming
    if proposed is None:
        return current
    if incoming.execution_generation != proposed.generation:
        raise StateError("Translation execution generation must come from its durable checkpoint.")
    selected = select_translation_checkpoint(stored, proposed)
    if selected is stored and proposed.sequence < stored.sequence:
        return current
    if (
        current.routing_key,
        current.plugin_name,
        current.execution_universal_ids,
        current.virtual_model_name,
        current.parameter_snapshot,
        current.parameter_overrides,
        current.startup_params,
        current.inference_params,
    ) != (
        incoming.routing_key,
        incoming.plugin_name,
        incoming.execution_universal_ids,
        incoming.virtual_model_name,
        incoming.parameter_snapshot,
        incoming.parameter_overrides,
        incoming.startup_params,
        incoming.inference_params,
    ):
        raise StateError("Translation orchestration cannot replace its accepted binding.")
    if stored.generation == proposed.generation and (
        current.tracking_id != incoming.tracking_id
        or current.request_payload != incoming.request_payload
    ):
        raise StateError("Translation invocation cannot replace its accepted request binding.")
    return incoming if selected == proposed else current
