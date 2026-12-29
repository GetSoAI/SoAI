"""SoAI - Cached model information list builders [backend/models/information/list_cache.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING

from core.concurrency.singleflight import AsyncSingleflight
from core.media.process_runtime import read_built_in_speech_runtime_status
from core.types.json_value import require_json_dict_list
from models.catalog import build_catalog_snapshot
from models.information.openai_list_builder import OpenAIModelCatalog, build_openai_model_catalog
from models.list_formatting import build_formatted_model_list

if TYPE_CHECKING:
    from core.state.state_names import PluginStateName
    from core.types.json import JSONDict
    from models.catalog import CatalogSnapshot
    from models.information.dependencies import ModelInformationServiceDependencies

__all__ = ("ModelInformationListCache",)


def _shallow_copy_formatted_model_list(
    cached: dict[str, list[JSONDict]],
) -> dict[str, list[JSONDict]]:
    return {category: list(models) for category, models in cached.items()}


class ModelInformationListCache:

    def __init__(
        self,
        deps: ModelInformationServiceDependencies,
        model_get_plugin_capability_profile: Callable[[str], Awaitable[JSONDict]],
    ) -> None:
        self._deps = deps
        self._model_get_plugin_capability_profile = model_get_plugin_capability_profile
        self._openai_model_list_cache: tuple[OpenAIModelCatalog, int, int] | None = None
        self._formatted_model_list_cache: tuple[dict[str, list[JSONDict]], int, int] | None = None
        self._cache_lock = asyncio.Lock()
        self._speech_runtime_status: PluginStateName | None = None
        self._revision = 0
        self._openai_list_singleflight: AsyncSingleflight[tuple[int, int], OpenAIModelCatalog] = (
            AsyncSingleflight(
                OpenAIModelCatalog.copy,
            )
        )
        self._formatted_list_singleflight: AsyncSingleflight[
            tuple[int, int], dict[str, list[JSONDict]]
        ] = AsyncSingleflight(
            _shallow_copy_formatted_model_list,
        )

    @property
    def revision(self) -> int:
        return self._revision

    async def invalidate(self) -> None:
        async with self._cache_lock:
            self._invalidate_locked()

    def _invalidate_locked(self) -> None:
        self._openai_model_list_cache = None
        self._formatted_model_list_cache = None
        self._revision += 1

    async def _read_catalog_source_state(self) -> tuple[int, PluginStateName]:
        state_version = await self._deps.state_aggregator.get_state_version()
        return state_version, await read_built_in_speech_runtime_status()

    def _refresh_speech_status_locked(self, status: PluginStateName) -> None:
        if self._speech_runtime_status != status:
            self._speech_runtime_status = status
            self._invalidate_locked()

    async def get_openai_formatted_list(self) -> JSONDict:
        return (await self._get_openai_model_catalog()).payload

    async def get_available_model_catalog(self) -> JSONDict:
        catalog = await self._get_openai_model_catalog()
        entries = require_json_dict_list(catalog.payload.get("data"), label="OpenAI model catalog")
        for entry in entries:
            model_id = entry.get("id")
            if isinstance(model_id, str):
                universal_id = catalog.universal_ids_by_model_id.get(model_id)
                if universal_id is not None:
                    entry["universal_id"] = universal_id
        catalog.payload["data"] = entries
        return catalog.payload

    async def _get_openai_model_catalog(self) -> OpenAIModelCatalog:
        current_state_version, speech_runtime_status = await self._read_catalog_source_state()
        async with self._cache_lock:
            self._refresh_speech_status_locked(speech_runtime_status)
            revision = self._revision
            cached = self._get_cached_openai_list(current_state_version, revision)
        if cached is not None:
            return cached.copy()
        return await self._openai_list_singleflight.execute_or_wait(
            (current_state_version, revision),
            lambda: self._build_openai_list(current_state_version, revision, speech_runtime_status),
        )

    def _get_cached_openai_list(
        self, state_version: int, revision: int
    ) -> OpenAIModelCatalog | None:
        entry = self._openai_model_list_cache
        return entry[0] if entry is not None and entry[1:] == (state_version, revision) else None

    async def _build_openai_list(
        self, state_version: int, revision: int, speech_runtime_status: PluginStateName
    ) -> OpenAIModelCatalog:
        async with self._cache_lock:
            cached = self._get_cached_openai_list(state_version, revision)
            if cached is not None:
                return cached
        catalog_snapshot = await self._read_versioned_catalog(speech_runtime_status)
        response = await build_openai_model_catalog(
            catalog_snapshot=catalog_snapshot,
            database_models=self._deps.database_models,
            param_manager=self._deps.param_manager,
            installed_plugin_names_ref=self._deps.installed_plugin_names_ref,
            model_get_plugin_capability_profile=self._model_get_plugin_capability_profile,
        )
        async with self._cache_lock:
            existing = self._openai_model_list_cache
            snapshot_version = self._publishable_snapshot_version(
                catalog_snapshot, revision, existing[1] if existing is not None else None
            )
            if snapshot_version is not None:
                self._openai_model_list_cache = (response, snapshot_version, revision)
        return response

    async def _read_versioned_catalog(
        self, speech_runtime_status: PluginStateName
    ) -> CatalogSnapshot:
        return await build_catalog_snapshot(
            database_models=self._deps.database_models,
            database_plugins=self._deps.database_plugins,
            plugin_manager=self._deps.plugin_manager,
            state_aggregator=self._deps.state_aggregator,
            routing_config_holder=self._deps.routing_config_holder,
            include_state_version=True,
            speech_runtime_status=speech_runtime_status,
        )

    async def get_formatted_list(self) -> dict[str, list[JSONDict]]:
        current_state_version, speech_runtime_status = await self._read_catalog_source_state()
        async with self._cache_lock:
            self._refresh_speech_status_locked(speech_runtime_status)
            revision = self._revision
            cached = self._get_cached_formatted_list(current_state_version, revision)
            if cached is not None:
                return _shallow_copy_formatted_model_list(cached)
        return await self._formatted_list_singleflight.execute_or_wait(
            (current_state_version, revision),
            lambda: self._build_formatted_list(
                current_state_version, revision, speech_runtime_status
            ),
        )

    def _get_cached_formatted_list(
        self, state_version: int, revision: int
    ) -> dict[str, list[JSONDict]] | None:
        entry = self._formatted_model_list_cache
        if entry is not None and entry[1:] == (state_version, revision):
            return entry[0]
        return None

    async def _build_formatted_list(
        self, state_version: int, revision: int, speech_runtime_status: PluginStateName
    ) -> dict[str, list[JSONDict]]:
        async with self._cache_lock:
            cached = self._get_cached_formatted_list(state_version, revision)
            if cached is not None:
                return cached
        catalog_snapshot = await self._read_versioned_catalog(speech_runtime_status)
        result = await build_formatted_model_list(
            catalog_snapshot=catalog_snapshot,
            installed_plugin_names=self._deps.installed_plugin_names_ref(),
            database_models=self._deps.database_models,
            param_manager=self._deps.param_manager,
            get_plugin_info_cached=self._deps.model_registry.get_plugin_info,
        )
        async with self._cache_lock:
            existing = self._formatted_model_list_cache
            snapshot_version = self._publishable_snapshot_version(
                catalog_snapshot, revision, existing[1] if existing is not None else None
            )
            if snapshot_version is not None:
                self._formatted_model_list_cache = (
                    result,
                    snapshot_version,
                    revision,
                )
        return result

    def _publishable_snapshot_version(
        self, snapshot: CatalogSnapshot, revision: int, published_version: int | None
    ) -> int | None:
        version = snapshot.state_version
        if self._revision != revision or version is None:
            return None
        return version if published_version is None or version > published_version else None
