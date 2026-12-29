"""SoAI - Bounded model discovery provider phase coordination [backend/models/discovery/provider_bounded_execution.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING

from core.models.discovery_snapshot import ModelDiscoverySnapshot
from core.plugins.protocols_instance import PluginInstanceProtocol
from core.timing.constants import LONG_IDLE_TIMEOUT_SEC
from core.types.json import JSONDict
from core.types.json_value import copy_json_dict

__all__ = (
    "DISCOVERY_CONCURRENCY_LIMIT",
    "PRE_CHECK_CONCURRENCY_LIMIT",
    "DiscoveryPassCoordination",
    "DiscoveryAdmission",
    "PluginCheckFailure",
    "PluginCheckSuccess",
    "PluginCheckUnchanged",
    "ProviderCatalogDiscovery",
)

PRE_CHECK_CONCURRENCY_LIMIT = 5
DISCOVERY_CONCURRENCY_LIMIT = 5


class DiscoveryAdmission(StrEnum):
    ADMITTED = "admitted"
    SKIPPED = "skipped"
    DEFERRED = "deferred"
    DOWNLOAD_PENDING = "download_pending"
    CANCELLED = "cancelled"
    TIMED_OUT = "timed_out"


@dataclass(frozen=True, slots=True)
class PluginCheckSuccess:
    plugin_name: str
    instance: PluginInstanceProtocol
    catalog_use: AsyncExitStack = field(default_factory=AsyncExitStack)
    provider_catalog_only: bool = False
    inspection_identity: str | None = None
    discovery_declaration: JSONDict | None = None
    configuration_fingerprint: str | None = None
    supports_provider_catalog: bool = False
    configured_storage_roots: tuple[str, ...] | None = None


@dataclass(frozen=True, slots=True)
class PluginCheckFailure:
    plugin_name: str
    error: Exception
    cleanup_task: asyncio.Task[None] | None = None
    retryable: bool = False


@dataclass(frozen=True, slots=True)
class PluginCheckUnchanged:
    plugin_name: str


@dataclass(frozen=True, slots=True)
class ProviderCatalogDiscovery:
    models: dict[str, JSONDict]


if TYPE_CHECKING:
    type PluginDiscoveryResult = dict[
        str, JSONDict
    ] | ProviderCatalogDiscovery | ModelDiscoverySnapshot | Exception | PluginCheckFailure | PluginCheckUnchanged | None


@dataclass(slots=True)
class DiscoveryPassCoordination:
    existing_models: dict[str, dict[str, JSONDict]]
    retry_degraded_inspection: bool = False
    provider_timeout_seconds: float = LONG_IDLE_TIMEOUT_SEC
    invalidated_paths: dict[str, tuple[str, ...]] = field(
        default_factory=dict[str, tuple[str, ...]]
    )
    precheck_permits: asyncio.Semaphore = field(
        default_factory=lambda: asyncio.Semaphore(PRE_CHECK_CONCURRENCY_LIMIT),
    )
    provider_permits: asyncio.Semaphore = field(
        default_factory=lambda: asyncio.Semaphore(DISCOVERY_CONCURRENCY_LIMIT),
    )

    def models_for_inspection(
        self, plugin_name: str, inspection_identity: str | None
    ) -> dict[str, JSONDict]:
        existing_models: dict[str, JSONDict] = {}
        for model_id, model in self.existing_models.get(plugin_name, {}).items():
            snapshot = copy_json_dict(model)
            inspection = snapshot.get("capability_inspection")
            if isinstance(inspection, dict):
                if inspection.get("plugin_identity") != inspection_identity:
                    snapshot.pop("capability_inspection", None)
                elif self.retry_degraded_inspection and inspection.get("outcome") == "degraded":
                    snapshot["capability_inspection"] = {**inspection, "outcome": "pending"}
            existing_models[model_id] = snapshot
        return existing_models
