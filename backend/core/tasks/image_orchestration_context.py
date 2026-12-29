"""SoAI - Image-owned orchestration checkpoint merging [backend/core/tasks/image_orchestration_context.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import replace

from core.errors.exceptions import StateError
from core.tasks.execution_budget import earliest_execution_budget
from core.tasks.orchestration_context import OrchestrationContext

__all__ = ("merge_image_orchestration_context",)


def merge_image_orchestration_context(
    current: OrchestrationContext,
    incoming: OrchestrationContext,
) -> OrchestrationContext:
    current_execution = current.image_execution
    incoming_execution = incoming.image_execution
    if current_execution is None:
        return incoming
    owner = current
    if incoming_execution is not None:
        current_outputs = current_execution.archived_outputs
        incoming_outputs = incoming_execution.archived_outputs
        same_output = current_outputs == incoming_outputs
        current_total = current_outputs.total if current_outputs is not None else None
        incoming_total = incoming_outputs.total if incoming_outputs is not None else None
        timing_replaced = (
            same_output
            and current_execution.execution_started_at_ms is not None
            and incoming_execution.update_sequence >= current_execution.update_sequence
            and incoming_execution.execution_started_at_ms
            != current_execution.execution_started_at_ms
        )
        if (
            current_execution.execution_duration_ms != incoming_execution.execution_duration_ms
            or timing_replaced
            or current_execution.policy != incoming_execution.policy
            or current_execution.output_count != incoming_execution.output_count
            or current_execution.maximum_attempts != incoming_execution.maximum_attempts
        ):
            raise StateError(
                "Image checkpoint cannot change its accepted policy, count or attempt limit."
            )
        if current_total != incoming_total:
            raise StateError("Studio output checkpoints cannot replace the accepted total.")
        if incoming_execution.update_sequence > current_execution.update_sequence:
            if incoming_execution.clock_observed_at_ms < current_execution.clock_observed_at_ms:
                raise StateError("Image checkpoint cannot move its clock authority backwards.")
            if not same_output:
                renewed_owner = (
                    incoming.execution_generation > current.execution_generation
                    and incoming.tracking_id != current.tracking_id
                )
                if not renewed_owner or current_outputs is None or incoming_outputs is None:
                    raise StateError("Studio output rollover requires a renewed execution owner.")
                if (
                    incoming_outputs.settled <= current_outputs.settled
                    or incoming_outputs.saved < current_outputs.saved
                    or incoming_outputs.blocked < current_outputs.blocked
                    or incoming_outputs.failed < current_outputs.failed
                ):
                    raise StateError(
                        "Studio output checkpoints cannot replace prior settled counts."
                    )
            owner = incoming
        elif (
            incoming_execution.update_sequence == current_execution.update_sequence
            and incoming_execution.to_dict() != current_execution.to_dict()
        ):
            raise StateError("Image execution checkpoints conflict at the same sequence.")
    event = owner.event
    other_event = incoming.event if owner is current else current.event
    if event is None and other_event is not None:
        if other_event.payload != owner.request_payload:
            raise StateError("Image replay event differs from its accepted request payload.")
        event = other_event
    if (
        incoming_execution is not None
        and current_execution.archived_outputs != incoming_execution.archived_outputs
    ):
        return replace(owner, event=event)
    return replace(
        incoming,
        event=event,
        tracking_id=owner.tracking_id,
        execution_generation=owner.execution_generation,
        execution_budget=earliest_execution_budget(
            (
                replace(current.execution_budget, generation=owner.execution_generation)
                if current.execution_budget is not None
                else None
            ),
            (
                replace(incoming.execution_budget, generation=owner.execution_generation)
                if incoming.execution_budget is not None
                else None
            ),
        ),
        excluded_universal_ids=owner.excluded_universal_ids,
        dedup_hash=None,
        dedup_lead_task_id=None,
        image_execution=owner.image_execution,
        image_binding=owner.image_binding,
        parameter_snapshot=owner.parameter_snapshot,
        startup_params=owner.startup_params,
        inference_params=owner.inference_params,
        parameter_version=owner.parameter_version,
        startup_param_fingerprint=owner.startup_param_fingerprint,
        execution_universal_ids=owner.execution_universal_ids,
        parameter_overrides=owner.parameter_overrides,
        virtual_model_name=owner.virtual_model_name,
        routing_key=owner.routing_key,
        plugin_name=owner.plugin_name,
        request_payload=owner.request_payload,
        request_event_type=owner.request_event_type,
        request_context_data=owner.request_context_data,
        required_capabilities=owner.required_capabilities,
        required_modalities=owner.required_modalities,
        request_source=owner.request_source,
        delivery_mode=owner.delivery_mode,
    )
