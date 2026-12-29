"""SoAI - Advisory Studio image candidate projection from planner eligibility [backend/orchestrator/scheduling/studio_image_candidates.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from core.errors.exceptions import (
    ServiceUnavailableError,
    SoAIError,
)
from core.media.image_capability_inspection import (
    read_image_discovery_variant_evidence,
    resolve_local_image_setup_issue,
)
from core.media.image_quantization import read_image_quantization
from core.models.model_info_fields import coerce_plugin_name, is_model_orphaned
from core.studio.image_operations import studio_image_operations
from core.studio.image_tool_capability import StudioImageToolCapability
from core.types.json import JSONDict
from orchestrator.image_execution_qualification import (
    image_discovery_variant_failure,
    resolve_image_backend_variant,
    resolve_image_device_failures,
)
from orchestrator.scheduling.studio_image_catalog_projection import (
    StudioImageCatalogStructure,
    StudioImageEntry,
    StudioImageProjection,
    project_studio_image_catalog,
    project_studio_image_pools,
)
from orchestrator.scheduling.studio_image_member_qualification import qualify_studio_image_members

if TYPE_CHECKING:
    from core.media.image_contracts import ImageOperation
    from core.state.state_names import PluginRuntimeStateName
    from core.studio.capture_candidate import ImageCaptureCandidate
    from orchestrator.scheduling.dependencies import SchedulerPlanningDependencies

    type _MemberResolution = dict[ImageOperation, ImageCaptureCandidate | str]
    type _BackendResolutions = dict[str, str | SoAIError]

__all__ = ("StudioImageCandidates",)

_ELIGIBLE_STATUSES = frozenset({"eligible", "on_cooldown"})


@dataclass(frozen=True, slots=True)
class _CatalogRevision:
    model_catalog: int
    parameter_profiles: int
    virtual_models: int


class StudioImageCandidates:
    def __init__(self, deps: SchedulerPlanningDependencies) -> None:
        self._deps = deps
        self._cached: tuple[_CatalogRevision, StudioImageCatalogStructure] | None = None
        self._targeted: tuple[_CatalogRevision, str, StudioImageCatalogStructure] | None = None
        self._build_lock = asyncio.Lock()
        self._targeted_build_lock = asyncio.Lock()

    async def _revision(self) -> _CatalogRevision:
        virtual_models = await self._deps.lifecycle.startup.get_virtual_model_revision()
        return _CatalogRevision(
            self._deps.model_information_service.model_catalog_revision,
            self._deps.queue.orchestrator_deps.param_manager.image_parameter_revision,
            virtual_models,
        )

    async def _structure(
        self, revision: _CatalogRevision, upscale_model: str | None, *, include_defaults: bool
    ) -> StudioImageCatalogStructure | None:
        lock = self._build_lock if upscale_model is None else self._targeted_build_lock
        async with lock:
            structure: StudioImageCatalogStructure | None
            if (
                upscale_model is not None
                and self._cached is not None
                and self._cached[0] == revision
            ):
                selected = self._cached[1].select_upscaler(upscale_model)
                if selected is not None:
                    return selected
            if upscale_model is None:
                if self._cached is not None and self._cached[0] == revision:
                    structure = self._cached[1]
                else:
                    structure = await self._compute_structure(revision, None)
                if structure is None:
                    return None
                if include_defaults and structure.projection.saved_values is None:
                    saved = (
                        await self._deps.model_information_service.model_get_saved_parameters_batch(
                            list(
                                dict.fromkeys(
                                    candidate.universal_id
                                    for candidate in structure.projection.candidates()
                                )
                            )
                        )
                    )
                    structure = replace(
                        structure, projection=replace(structure.projection, saved_values=saved)
                    )
                self._cached = (revision, structure)
                return structure
            if self._targeted is not None and self._targeted[:2] == (revision, upscale_model):
                return self._targeted[2]
            structure = await self._compute_structure(revision, upscale_model)
            if structure is not None:
                self._targeted = (revision, upscale_model, structure)
            return structure

    async def _live_eligibility(
        self, structure: StudioImageCatalogStructure
    ) -> StudioImageProjection:
        plugin_names = structure.local_plugins()
        breaker_snapshots = (
            await self._deps.eligibility.snapshot_circuit_breakers(plugin_names=plugin_names)
            if plugin_names
            else {}
        )

        plugin_statuses: dict[str, PluginRuntimeStateName] = {}
        resolutions: dict[str, _MemberResolution] = {}
        for member, operations in structure.projection.resolutions.items():
            information = structure.records.get(member)
            if information is not None and information.get("local_image_execution") is not None:
                decision = await self._deps.eligibility.evaluate_record(
                    member,
                    information,
                    set(),
                    breaker_snapshots=breaker_snapshots,
                    plugin_statuses=plugin_statuses,
                )
                if decision.status not in _ELIGIBLE_STATUSES or decision.model_info is None:
                    rejected: _MemberResolution = dict.fromkeys(
                        operations, f"model_{decision.status}"
                    )
                    resolutions[member] = rejected
                    continue
            resolutions[member] = operations
        return replace(structure.projection, resolutions=resolutions)

    async def _get_projection(
        self, *, include_defaults: bool, upscale_model: str | None = None
    ) -> tuple[StudioImageProjection, _BackendResolutions]:
        for _attempt in range(2):
            revision = await self._revision()
            structure = await self._structure(
                revision, upscale_model, include_defaults=include_defaults
            )
            if structure is None:
                continue
            state_version = await self._deps.state_aggregator.get_state_version()
            projected = await self._live_eligibility(structure)
            candidates = projected.candidates()
            backends: _BackendResolutions = {}
            backend_checks = [
                resolve_image_backend_variant(self._deps.plugin_manager, plugin_name, backends)
                for plugin_name in sorted(
                    {candidate.plugin_name for candidate in candidates}
                    | set(projected.unqualified_backends.values() if include_defaults else ())
                )
            ]
            await asyncio.gather(*backend_checks, return_exceptions=False)
            member_backends: _BackendResolutions = {
                candidate.universal_id: backends[candidate.plugin_name] for candidate in candidates
            }
            for member, variant in member_backends.items():
                if isinstance(variant, str) and (
                    failure := image_discovery_variant_failure(
                        projected.variant_evidence.get(member), variant
                    )
                ):
                    member_backends[member] = failure
            member_backends.update(
                await resolve_image_device_failures(
                    self._deps.plugin_manager,
                    {
                        candidate.universal_id: (candidate.plugin_name, requirements)
                        for candidate in candidates
                        if isinstance(member_backends[candidate.universal_id], str)
                        and (requirements := projected.quantizations.get(candidate.universal_id))
                        is not None
                    },
                )
            )
            if include_defaults:
                member_backends.update(
                    {
                        member: backends[plugin]
                        for member, plugin in projected.unqualified_backends.items()
                    }
                )
            if (
                revision == await self._revision()
                and state_version == await self._deps.state_aggregator.get_state_version()
            ):
                return projected, member_backends
        failure = ServiceUnavailableError(
            "Image model metadata changed while its capabilities were being read. Retry the request."
        )
        failure.public_message = failure.message
        failure.public_details = {"reason": "image_contract_changed"}
        raise failure

    async def _compute_structure(
        self, revision: _CatalogRevision, upscale_model: str | None
    ) -> StudioImageCatalogStructure | None:
        deps = self._deps
        pools = project_studio_image_pools(
            await deps.lifecycle.startup.get_virtual_model_map(name=upscale_model)
        )
        pool_members = list(dict.fromkeys(member for pool in pools for member in pool.members))
        if upscale_model is None:
            names, records = await deps.model_information_service.model_read_studio_image_catalog(
                pool_members
            )
            operations = studio_image_operations()
        else:
            identities = pool_members if pools else [upscale_model]
            records = await deps.model_information_service.model_get_info_batch(identities)
            direct = records.get(upscale_model)
            names = (
                {upscale_model: upscale_model}
                if not pools and direct is not None and not is_model_orphaned(direct)
                else {}
            )
            operations = ("image_upscale",)
        all_entries = (
            tuple(
                StudioImageEntry(identity, name, "model", (identity,))
                for identity, name in names.items()
            )
            + pools
        )
        discovery_issues = {
            member: reason
            for member, info in records.items()
            if (reason := resolve_local_image_setup_issue(info)) is not None
        }
        image_members = {
            member
            for member, info in records.items()
            if info.get("local_image_execution") is not None
        } | discovery_issues.keys()
        entries = tuple(entry for entry in all_entries if image_members.intersection(entry.members))
        projected_members = dict.fromkeys(member for entry in entries for member in entry.members)
        resolutions = await qualify_studio_image_members(
            deps.queue.orchestrator_deps.param_manager,
            tuple(projected_members),
            records,
            discovery_issues,
            operations,
            revision.parameter_profiles,
        )
        if resolutions is None or revision != await self._revision():
            return None
        unqualified_backends = {
            member: plugin_name
            for member, reason in discovery_issues.items()
            if reason == "image_backend_unavailable"
            and (plugin_name := coerce_plugin_name(records[member])) is not None
        }
        evidence = {
            member: variant
            for member in projected_members
            if (info := records.get(member)) is not None
            and (variant := read_image_discovery_variant_evidence(info)) is not None
        }
        quantizations = {
            member: requirements
            for member in projected_members
            if (info := records.get(member)) is not None
            and (requirements := read_image_quantization(info.get("image_quantization")))
            is not None
        }
        return StudioImageCatalogStructure(
            StudioImageProjection(
                entries, resolutions, unqualified_backends, evidence, quantizations=quantizations
            ),
            records,
            frozenset(pool.model for pool in pools),
        )

    async def project_studio_image_candidates(self) -> JSONDict:
        projection, backends = await self._get_projection(include_defaults=True)
        return project_studio_image_catalog(projection, backends)

    async def resolve_studio_image_tool_capabilities(
        self, *, upscale_model: str | None = None
    ) -> tuple[StudioImageToolCapability, ...]:
        projection, backends = await self._get_projection(
            include_defaults=False, upscale_model=upscale_model
        )
        return tuple(
            StudioImageToolCapability(entry.model, resolved.operation, resolved.profile.definitions)
            for entry in projection.entries
            for member in entry.members
            for resolved in projection.resolutions[member].values()
            if not isinstance(resolved, str) and isinstance(backends[member], str)
        )
