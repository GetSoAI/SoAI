"""SoAI - Model discovery presentation state and ordered deltas [backend/models/discovery/progress.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal
from uuid import uuid4

from core.concurrency.cancellation_cleanup import uncancel_then_cleanup
from core.database.model_discovery_mutations import ModelDiscoveryCommitOutcome
from core.di.validation import require_dependencies
from core.events.protocols import EventBusProtocol
from core.events.types_models_model_events import ModelDiscoveryChangedEvent
from core.models.artifact_observation import model_discovery_artifact_id, model_record_artifact_id
from core.models.discovery_report import ModelDiscoveryReport
from core.models.discovery_snapshot import ModelDiscoverySnapshot
from core.models.provider_backing import get_model_provider_id
from core.timing.epoch import epoch_ms
from core.types.json import JSONDict
from core.types.json_value import copy_json_dict
from core.validation.strings import coerce_optional_trimmed_str
from models.discovery.progress_delivery import ModelDiscoveryProgressDelivery
from models.discovery.provider_bounded_execution import DiscoveryAdmission, PluginCheckFailure
from models.discovery.reconciliation import model_slot_occupant
from models.discovery.record_preparation import index_model_candidates

__all__ = ("ModelDiscoveryProgress", "ModelDiscoveryProgressDependencies")

if TYPE_CHECKING:
    from models.discovery.provider_bounded_execution import PluginDiscoveryResult


@dataclass(frozen=True, slots=True)
class ModelDiscoveryProgressDependencies:
    event_bus: EventBusProtocol

    def __post_init__(self) -> None:
        require_dependencies(owner="ModelDiscoveryProgressDependencies", event_bus=self.event_bus)


class ModelDiscoveryProgress:
    def __init__(self, deps: ModelDiscoveryProgressDependencies) -> None:
        self._delivery = ModelDiscoveryProgressDelivery(deps.event_bus)
        self._instance_id = uuid4().hex
        self._generation = 0
        self._revision = 0
        self._running = False
        self._updated_at_ms = int(epoch_ms())
        self._candidates: dict[str, JSONDict] = {}
        self._publication_lock = asyncio.Lock()
        self._catalog_ids: set[str] = set()
        self._removed_catalog_ids: set[str] = set()
        self._existing_models: dict[str, dict[str, JSONDict]] = {}
        self._cleanup_generations: dict[str, int] = {}
        self._artifact_models: dict[tuple[str, str], list[str]] = {}
        self._pending_replacements: dict[str, list[str]] = {}

    def snapshot(self) -> JSONDict:
        return copy_json_dict({**self._envelope(), "candidates": list(self._candidates.values())})

    def _envelope(self) -> JSONDict:
        return {
            "instance_id": self._instance_id,
            "generation": self._generation,
            "revision": self._revision,
            "running": self._running,
            "updated_at_ms": self._updated_at_ms,
        }

    def committed(self, outcome: ModelDiscoveryCommitOutcome) -> None:
        self._catalog_ids.update(outcome.committed_universal_ids)
        self._catalog_ids.difference_update(outcome.removed_universal_ids)
        self._removed_catalog_ids.update(outcome.removed_universal_ids)

    @asynccontextmanager
    async def execution(
        self,
        existing_models: dict[str, dict[str, JSONDict]],
        cancelled_by_control: Callable[[], bool],
    ) -> AsyncGenerator[int]:
        cancelled = False
        try:
            yield await self.begin(existing_models)
        except asyncio.CancelledError:
            cancelled = True
            raise
        finally:
            await uncancel_then_cleanup(self.finish(cancelled=cancelled or cancelled_by_control()))

    @staticmethod
    def _has_model_in(candidate: JSONDict, catalog_ids: set[str]) -> bool:
        identifiers = candidate["model_ids"]
        return isinstance(identifiers, list) and any(
            isinstance(identifier, str) and identifier in catalog_ids for identifier in identifiers
        )

    async def begin(self, existing_models: dict[str, dict[str, JSONDict]]) -> int:
        async with self._publication_lock:
            self._generation += 1
            self._running = True
            self._removed_catalog_ids.clear()
            self._pending_replacements.clear()
            self._catalog_ids = {
                identifier
                for records in existing_models.values()
                for record in records.values()
                if isinstance(identifier := record.get("universal_id"), str)
            }
            self._candidates = {
                identifier: candidate
                for identifier, candidate in self._candidates.items()
                if candidate["status"] == "cleanup_pending"
                or candidate["status"] == "rejected"
                and self._has_model_in(candidate, self._catalog_ids)
            }
            self._existing_models = existing_models
            self._artifact_models = {}
            for plugin, records in existing_models.items():
                for record in records.values():
                    artifact_id = model_record_artifact_id(record)
                    model_id = record.get("universal_id")
                    if not isinstance(model_id, str):
                        continue
                    artifacts = {artifact_id} if artifact_id is not None else set[str]()
                    if provider_id := get_model_provider_id(record):
                        artifacts.add(model_discovery_artifact_id(f"provider:{provider_id}"))
                    for artifact_id in artifacts:
                        key = (plugin, artifact_id)
                        if key not in self._artifact_models:
                            self._artifact_models[key] = []
                        self._artifact_models[key].append(model_id)
            self._publish(list(self._candidates.values()), reset=True)
            return self._generation

    async def report(
        self,
        generation: int,
        plugin_name: str,
        report: ModelDiscoveryReport,
        *,
        artifact_id: str | None = None,
    ) -> None:
        async with self._publication_lock:
            if not self._running or generation != self._generation:
                return
            artifact_id = artifact_id or model_discovery_artifact_id(report.artifact_path)
            identifier = f"discovery:{plugin_name}:{artifact_id}"
            previous = self._candidates.get(identifier)
            if previous is None and report.type == "progress":
                return
            if previous is not None and report.type in {"candidate", "progress"}:
                return
            status = "inspecting"
            model_ids: list[str] = []
            if report.type == "ready" and report.snapshot is not None:
                status = "ready"
                indexed = index_model_candidates(
                    {plugin_name: report.snapshot},
                    None if report.snapshot.is_partial_local_inventory else self._existing_models,
                )
                model_ids = sorted(indexed["candidate_records_by_universal_id"])
                if (
                    report.reason is None
                    and set(model_ids) - self._catalog_ids
                    and any(
                        model_slot_occupant(record, self._existing_models) is not None
                        for record in indexed["candidate_records_by_universal_id"].values()
                    )
                ):
                    status = "inspecting"
                    self._pending_replacements[identifier] = model_ids
                elif report.reason is not None or set(model_ids) - self._catalog_ids:
                    status = "rejected"
            elif report.type == "rejected":
                status = "rejected"
            elif previous is not None:
                status = str(previous["status"])
            bound_ids = (
                previous["model_ids"]
                if previous is not None
                else self._artifact_models.get((plugin_name, artifact_id), [])
            )
            candidate: JSONDict = {
                "id": identifier,
                "artifact_id": artifact_id,
                "plugin": plugin_name,
                "name": coerce_optional_trimmed_str(report.name)
                or (previous["name"] if previous is not None else None)
                or os.path.basename(os.path.normpath(report.artifact_path)).strip()
                or plugin_name,
                "status": status,
                "reason": (
                    "catalog_changed"
                    if report.type == "ready" and status == "rejected" and report.reason is None
                    else report.reason
                ),
                "model_ids": (
                    sorted(set(model_ids)) if status == "ready" else bound_ids or model_ids
                ),
            }
            if candidate == previous:
                return
            self._candidates[identifier] = candidate
            if status == "ready" and model_ids:
                self._artifact_models[plugin_name, artifact_id] = model_ids
            self._publish([candidate], reset=False)

    async def report_unavailable_storage(
        self, generation: int, plugin_name: str, model_ids: tuple[str, ...]
    ) -> None:
        unavailable = set(model_ids)
        report = ModelDiscoveryReport(
            "rejected", 1, plugin_name, None, None, "storage_unavailable", None, None
        )
        artifact_ids = [
            artifact_id
            for (owner, artifact_id), bound_ids in self._artifact_models.items()
            if owner == plugin_name and unavailable.intersection(bound_ids)
        ]
        for artifact_id in artifact_ids:
            await self.report(generation, plugin_name, report, artifact_id=artifact_id)

    async def settle_admission(
        self,
        generation: int,
        plugin: str,
        result: PluginDiscoveryResult,
        admission: DiscoveryAdmission,
        *,
        deferred: bool,
    ) -> None:
        if admission is DiscoveryAdmission.CANCELLED:
            await self.settle_scope(generation, plugin, status="cancelled")
        elif isinstance(result, PluginCheckFailure) and result.cleanup_task is not None:
            await self.settle_scope(generation, plugin, status="cleanup_pending")
        elif (
            admission is DiscoveryAdmission.ADMITTED
            and not deferred
            and isinstance(result, ModelDiscoverySnapshot)
            and result.storage_root_fingerprints is not None
            and result.invalid_universal_ids
        ):
            await self.report_unavailable_storage(generation, plugin, result.invalid_universal_ids)

    async def settle_scope(
        self,
        generation: int,
        plugin: str,
        *,
        status: Literal["cleanup_pending", "rejected", "cancelled"],
    ) -> None:
        async with self._publication_lock:
            if status == "cleanup_pending":
                if generation != self._generation:
                    return
                self._cleanup_generations[plugin] = generation
            elif status == "cancelled":
                if generation != self._generation:
                    return
            else:
                if self._cleanup_generations.get(plugin) != generation:
                    return
                self._cleanup_generations.pop(plugin)
            changed: list[JSONDict] = []
            for identifier, previous in self._candidates.items():
                if previous["plugin"] != plugin or previous["status"] != (
                    "cleanup_pending" if status == "rejected" else "inspecting"
                ):
                    continue
                candidate = {
                    **previous,
                    "status": status,
                    "reason": "cancelled" if status == "cancelled" else "inspection_incomplete",
                }
                self._candidates[identifier] = candidate
                changed.append(candidate)
            if changed:
                self._publish(changed, reset=False)

    async def finish(self, *, cancelled: bool = False) -> None:
        async with self._publication_lock:
            self._running = False
            changed: list[JSONDict] = []
            for identifier, previous in self._candidates.items():
                candidate: JSONDict
                if (
                    previous["status"] == "rejected"
                    and self._has_model_in(previous, self._removed_catalog_ids)
                    and not self._has_model_in(previous, self._catalog_ids)
                ):
                    candidate = {**previous, "status": "ready", "reason": None, "model_ids": []}
                elif previous["status"] == "inspecting":
                    replacement = self._pending_replacements.get(identifier)
                    if replacement and self._catalog_ids.issuperset(replacement):
                        candidate = {
                            **previous,
                            "status": "ready",
                            "reason": None,
                            "model_ids": replacement,
                        }
                    else:
                        candidate = {
                            **previous,
                            "status": "cancelled" if cancelled else "rejected",
                            "reason": "cancelled" if cancelled else "inspection_incomplete",
                        }
                else:
                    continue
                self._candidates[identifier] = candidate
                changed.append(candidate)
            self._pending_replacements.clear()
            self._publish(changed, reset=False)

    def _publish(self, candidates: list[JSONDict], *, reset: bool) -> None:
        self._revision += 1
        self._updated_at_ms = int(epoch_ms())
        self._delivery.publish(
            ModelDiscoveryChangedEvent(
                payload={
                    **self._envelope(),
                    "candidates": candidates,
                    "reset": reset,
                }
            )
        )
