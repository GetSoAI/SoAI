"""SoAI - Scheduler model eligibility evaluation for planning [backend/orchestrator/scheduling/model_eligibility.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Callable, Coroutine, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.di.validation import require_dependencies
from core.errors.error_types import ErrorType
from core.media.built_in_speech_catalog import is_built_in_speech_unavailable
from core.models.model_info_fields import coerce_plugin_name
from core.models.protocols import ModelInformationServiceProtocol
from core.models.provider_backing import is_provider_backed_model
from core.openai.image_request_support import image_request_support_error
from core.orchestrator.protocols_lifecycle import OrchestratorCircuitBreakersProtocol
from core.state.protocols import StateAggregatorProtocol
from core.state.provider_backed_availability import (
    PROVIDER_BACKED_IGNORED_PLUGIN_STATES,
)
from core.state.state_transition_sets import (
    ELIGIBILITY_PROHIBITIVE_STATES,
    SCHEDULER_MANUAL_INTERVENTION_STATES,
)
from core.validation.boolean_coercion import coerce_bool_with_default
from orchestrator.internal_protocols import TransientFailureCooldownsProtocol
from orchestrator.scheduling.model_eligibility_result import (
    ModelEligibilityResult,
)
from orchestrator.scheduling.plugin_action_failure import build_prohibitive_state_failure
from orchestrator.scheduling.plugin_requirements import (
    RequirementEvaluation,
    evaluate_model_requirements,
)

if TYPE_CHECKING:
    from core.orchestrator.execution_plan import ExecutionRequirements
    from core.state.state_names import PluginRuntimeStateName
    from core.types.json import JSONDict

__all__ = ("ModelEligibilityDependencies", "ModelEligibilityEvaluator")


@dataclass(frozen=True, slots=True)
class ModelEligibilityDependencies:
    model_information_service: ModelInformationServiceProtocol
    state_aggregator: StateAggregatorProtocol
    circuit_breakers: OrchestratorCircuitBreakersProtocol
    transient_failures: TransientFailureCooldownsProtocol
    set_deferral_reason: Callable[[str | None, str], Coroutine[None, None, None]]

    def __post_init__(self) -> None:
        require_dependencies(
            owner="ModelEligibilityDependencies",
            model_information_service=self.model_information_service,
            state_aggregator=self.state_aggregator,
            circuit_breakers=self.circuit_breakers,
            transient_failures=self.transient_failures,
            set_deferral_reason=self.set_deferral_reason,
        )


class ModelEligibilityEvaluator:
    def __init__(self, deps: ModelEligibilityDependencies) -> None:
        self._deps = deps

    async def evaluate(
        self,
        universal_id: str,
        exclusions: set[str],
        requirements: ExecutionRequirements | None = None,
    ) -> ModelEligibilityResult:
        if universal_id in exclusions:
            return ModelEligibilityResult("unavailable")
        model_info = await self._deps.model_information_service.model_get_info(universal_id)
        plugin_name = coerce_plugin_name(model_info) if model_info else None
        if model_info is not None and plugin_name and not is_provider_backed_model(model_info):
            await self._deps.circuit_breakers.is_circuit_breaker_open(plugin_name)
        result = await self.evaluate_record(universal_id, model_info, exclusions, requirements)
        await self._record_deferral(universal_id, result)
        return result

    async def evaluate_batch(
        self,
        universal_ids: Sequence[str],
        exclusions: set[str],
        requirements: ExecutionRequirements | None = None,
    ) -> list[ModelEligibilityResult]:
        included = list(
            dict.fromkeys(identity for identity in universal_ids if identity not in exclusions)
        )
        records = (
            await self._deps.model_information_service.model_get_info_batch(included)
            if included
            else {}
        )
        local_plugins = dict.fromkeys(
            plugin
            for identity in included
            if (record := records.get(identity))
            and (plugin := coerce_plugin_name(record))
            and not is_provider_backed_model(record)
        )
        for plugin in local_plugins:
            await self._deps.circuit_breakers.is_circuit_breaker_open(plugin)
        breakers = (
            await self.snapshot_circuit_breakers(plugin_names=frozenset(local_plugins))
            if local_plugins
            else {}
        )
        statuses: dict[str, PluginRuntimeStateName] = {}
        decisions: list[ModelEligibilityResult] = []
        for identity in universal_ids:
            decision = await self.evaluate_record(
                identity,
                records.get(identity),
                exclusions,
                requirements,
                breaker_snapshots=breakers,
                plugin_statuses=statuses,
            )
            await self._record_deferral(identity, decision)
            decisions.append(decision)
        return decisions

    async def _record_deferral(self, identity: str, decision: ModelEligibilityResult) -> None:
        if decision.deferral_reason:
            await self._deps.set_deferral_reason(identity, decision.deferral_reason)

    async def snapshot_circuit_breakers(
        self, *, plugin_names: frozenset[str]
    ) -> dict[str, JSONDict]:
        return await self._deps.circuit_breakers.get_all_circuit_breaker_snapshots(
            plugin_names=plugin_names
        )

    async def evaluate_record(
        self,
        universal_id: str,
        model_info: JSONDict | None,
        exclusions: set[str],
        requirements: ExecutionRequirements | None = None,
        *,
        breaker_snapshots: Mapping[str, JSONDict] | None = None,
        plugin_statuses: dict[str, PluginRuntimeStateName] | None = None,
    ) -> ModelEligibilityResult:
        if universal_id in exclusions:
            return ModelEligibilityResult("unavailable")
        if not model_info:
            return ModelEligibilityResult("unavailable", missing_from_catalog=model_info is None)
        if not coerce_bool_with_default(model_info.get("is_enabled"), default=True, strict=True):
            return ModelEligibilityResult(
                "unavailable", deferral_reason=f"Model '{universal_id}' is disabled."
            )
        if model_info.get("status", "active") != "active":
            return ModelEligibilityResult("unavailable")
        plugin_name = coerce_plugin_name(model_info)
        if plugin_name is None:
            return ModelEligibilityResult("unavailable")
        effective_requirements: ExecutionRequirements = (
            requirements if requirements is not None else {"capabilities": (), "modalities": ()}
        )
        capabilities = effective_requirements["capabilities"]
        modalities = effective_requirements["modalities"]
        evaluation: RequirementEvaluation | None = None
        if capabilities or modalities:
            evaluation = evaluate_model_requirements(
                model_info=model_info, capabilities=capabilities, modalities=modalities
            )
            if not evaluation.meets:
                return ModelEligibilityResult("unsupported", model_info, evaluation)
        image_request = effective_requirements.get("image_request")
        if image_request is not None:
            image_failure = image_request_support_error(model_info, image_request)
            if image_failure is not None:
                return ModelEligibilityResult(
                    "unsupported",
                    model_info,
                    evaluation,
                    str(image_failure),
                    request_error=image_failure,
                )
        provider_backed = is_provider_backed_model(model_info)
        prohibitive_states = (
            ELIGIBILITY_PROHIBITIVE_STATES - PROVIDER_BACKED_IGNORED_PLUGIN_STATES
            if provider_backed
            else ELIGIBILITY_PROHIBITIVE_STATES
        )
        plugin_state = plugin_statuses.get(plugin_name) if plugin_statuses is not None else None
        if plugin_state is None:
            plugin_state = await self._deps.state_aggregator.get_plugin_status(plugin_name)
            if plugin_statuses is not None:
                plugin_statuses[plugin_name] = plugin_state
        speech_unavailable = is_built_in_speech_unavailable(plugin_name, plugin_state)
        if speech_unavailable or plugin_state in prohibitive_states:
            failure = build_prohibitive_state_failure(plugin_name, plugin_state)
            return ModelEligibilityResult(
                (
                    "unavailable"
                    if speech_unavailable or plugin_state in SCHEDULER_MANUAL_INTERVENTION_STATES
                    else "on_cooldown"
                ),
                model_info,
                evaluation,
                failure.operator_reason,
                failure=failure,
                unavailable_due_to_failure=failure.error_type
                in {ErrorType.PLUGIN_UNAVAILABLE, ErrorType.PLUGIN_QUARANTINED},
            )
        if self._deps.transient_failures.is_on_cooldown(universal_id):
            return ModelEligibilityResult(
                "on_cooldown",
                model_info,
                evaluation,
                f"Model '{universal_id}' is on cooldown after repeated failures.",
                unavailable_due_to_failure=True,
            )
        if not provider_backed:
            if breaker_snapshots is None:
                breaker_snapshots = await self.snapshot_circuit_breakers(
                    plugin_names=frozenset({plugin_name})
                )
            snapshot = breaker_snapshots.get(plugin_name)
            if snapshot is not None and snapshot.get("is_open") is True:
                return ModelEligibilityResult(
                    "on_cooldown",
                    model_info,
                    evaluation,
                    f"Plugin '{plugin_name}' is temporarily unavailable (circuit breaker open).",
                    unavailable_due_to_failure=True,
                )
        return ModelEligibilityResult("eligible", model_info, evaluation)
