"""SoAI - Routing rejection settlement after execution cleanup [backend/orchestrator/execution/routing_rejection.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.errors.error_types import ErrorType
from core.errors.public_projection import project_public_error
from core.logging.trace import get_logger
from core.openai.request_requirement_failures import (
    OpenAIRequestRequirementMismatch,
    build_openai_request_requirement_public_error,
)
from core.orchestrator.execution_plan import DEFAULT_NO_VALID_MODELS_REASON
from core.tasks.errors import TASK_STATE_PERSISTENCE_FAILED_MESSAGE
from orchestrator.execution.internal_protocols import OutcomeManagerProtocol
from orchestrator.execution.invocation_outcome import RoutingRejection
from orchestrator.queueing.internal_protocols import QueueServiceView
from orchestrator.queueing.routing_transition import (
    CandidateRevalidationDecision,
    commit_routing_transition,
)
from orchestrator.requeue_attempts import RequeueAttemptSpec, execute_requeue_attempt
from orchestrator.requeue_preparation import prepare_task_for_requeue

__all__ = ("requeue_rejected_execution",)

LOGGER_NAME = "SoAI.orchestrator.execution.routing_rejection"


async def requeue_rejected_execution(
    queue: QueueServiceView, outcomes: OutcomeManagerProtocol, rejection: RoutingRejection
) -> None:
    terminal_direct_rejection = (
        rejection.task.require_orchestration_context().virtual_model_name is None
        and rejection.eligibility.status in {"unavailable", "unsupported"}
    )
    prepared = (
        rejection.task if terminal_direct_rejection else prepare_task_for_requeue(rejection.task)
    )
    transition = await commit_routing_transition(
        queue,
        CandidateRevalidationDecision(
            rejection.task, prepared.require_orchestration_context(), rejection.eligibility
        ),
    )
    if transition.status == "stale":
        return
    if transition.status == "applied":
        if terminal_direct_rejection:
            requirements = rejection.eligibility.requirements
            request_error = rejection.eligibility.request_error
            public_error = (
                project_public_error(request_error)
                if request_error is not None
                else (
                    build_openai_request_requirement_public_error(
                        OpenAIRequestRequirementMismatch(
                            requirements.missing_capabilities, requirements.missing_modalities
                        )
                    )
                    if rejection.eligibility.status == "unsupported"
                    and requirements is not None
                    and not requirements.meets
                    and (requirements.missing_capabilities or requirements.missing_modalities)
                    else None
                )
            )
            failure = rejection.eligibility.failure
            reason = DEFAULT_NO_VALID_MODELS_REASON
            error_type = ErrorType.SERVICE_UNAVAILABLE
            if public_error is not None:
                reason = public_error.message
                error_type = ErrorType.INVALID_REQUEST
            elif failure is not None:
                reason = failure.message
                error_type = failure.error_type
                public_error = failure.public_error
            await outcomes.fail_task(
                transition.task,
                reason,
                allow_failover=False,
                error_type=error_type,
                reason_is_public=True,
                public_error=public_error,
            )
            return
        result = await execute_requeue_attempt(
            queue,
            queue.task_registry,
            transition.task,
            spec=RequeueAttemptSpec(
                logger=get_logger(LOGGER_NAME),
                operation="orchestrator.routing_rejection.requeue",
                close_priority_cycle=True,
                close_plugin_cycle=False,
            ),
        )
        if result.requeued or result.superseded:
            return
    await outcomes.fail_task(
        transition.task, TASK_STATE_PERSISTENCE_FAILED_MESSAGE, allow_failover=False
    )
