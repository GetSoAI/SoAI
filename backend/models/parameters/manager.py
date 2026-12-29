"""SoAI - Plugin parameter schema management and classification [backend/models/parameters/manager.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import TYPE_CHECKING, TypedDict

from core.di.validation import require_dependencies
from core.errors.exceptions import ValidationError
from core.logging.protocols import LoggerProtocol
from core.media.built_in_image_identity import built_in_image_models
from core.media.built_in_image_runtime import built_in_image_parameter_schema
from core.media.built_in_speech_catalog import BUILT_IN_SPEECH_RUNTIME
from core.models.image_parameter_profile import (
    ImageParameterProfile,
    resolve_image_parameter_profile,
)
from core.models.parameter_context import classify_parameter_values
from core.types.json import is_json_dict
from core.types.json_value import copy_json_dict, copy_json_value
from core.validation.identifiers import collapse_identifier
from models.parameters.category_projection import copy_used_parameter_categories
from models.parameters.registration_candidate import (
    ParameterInfo,
    ParameterRegistrationCandidate,
    build_parameter_registration_candidate,
)

if TYPE_CHECKING:
    from core.types.json import JSONDict, JSONValue

__all__ = (
    "ParameterInfo",
    "ParameterManager",
    "ParameterManagerDependencies",
    "ParameterSchema",
)


@dataclass(frozen=True, slots=True)
class ParameterManagerDependencies:
    logger: LoggerProtocol

    def __post_init__(self) -> None:
        require_dependencies(
            owner="ParameterManagerDependencies",
            logger=self.logger,
        )


def _log_parameter_manager_initialized(target_logger: LoggerProtocol) -> LoggerProtocol:
    target_logger.debug("Dynamic ParameterManager initialized.")
    return target_logger


class ParameterSchema(TypedDict):
    backends: dict[str, JSONDict]
    parameter_categories_by_plugin: dict[str, JSONDict]
    image_operation_profiles_by_plugin: dict[str, JSONValue]


def _record_registration(
    schema: ParameterSchema,
    cache: dict[str, dict[str, ParameterInfo]],
    plugin_name: str,
    candidate: ParameterRegistrationCandidate,
) -> bool:
    previous_profiles = schema["image_operation_profiles_by_plugin"].get(plugin_name)
    image_profiles_changed = previous_profiles != candidate.image_operation_profiles or (
        candidate.image_operation_profiles is not None
        and schema["backends"].get(plugin_name) != candidate.definitions
    )
    schema["backends"][plugin_name] = candidate.definitions
    if candidate.categories:
        schema["parameter_categories_by_plugin"][plugin_name] = candidate.categories
    else:
        schema["parameter_categories_by_plugin"].pop(plugin_name, None)
    schema["image_operation_profiles_by_plugin"][plugin_name] = candidate.image_operation_profiles
    cache[plugin_name] = candidate.cache
    return image_profiles_changed


def _built_in_parameter_state() -> tuple[ParameterSchema, dict[str, dict[str, ParameterInfo]]]:
    schema: ParameterSchema = {
        "backends": {},
        "parameter_categories_by_plugin": {},
        "image_operation_profiles_by_plugin": {},
    }
    cache: dict[str, dict[str, ParameterInfo]] = {}
    _record_registration(
        schema,
        cache,
        BUILT_IN_SPEECH_RUNTIME,
        build_parameter_registration_candidate(BUILT_IN_SPEECH_RUNTIME, {"parameters": {}}),
    )
    for model in built_in_image_models():
        _record_registration(
            schema,
            cache,
            model.runtime,
            build_parameter_registration_candidate(
                model.runtime, built_in_image_parameter_schema(model)
            ),
        )
    return schema, cache


class ParameterManager:

    def __init__(self, deps: ParameterManagerDependencies) -> None:
        self._logger = _log_parameter_manager_initialized(deps.logger)
        self.parameter_schema, self.unified_cache = _built_in_parameter_state()
        self.lock = asyncio.Lock()
        self._image_parameter_revision = 0

    @property
    def image_parameter_revision(self) -> int:
        return self._image_parameter_revision

    async def initialize(self) -> None:
        async with self.lock:
            rebuilt_cache: dict[str, dict[str, ParameterInfo]] = {}
            backends = self.parameter_schema.get("backends", {})
            for plugin_name, definitions in backends.items():
                categories = self.parameter_schema["parameter_categories_by_plugin"].get(
                    plugin_name,
                    {},
                )
                candidate = build_parameter_registration_candidate(
                    plugin_name,
                    {
                        "parameters": definitions,
                        "parameter_categories": categories,
                        "image_operation_profiles": self.parameter_schema[
                            "image_operation_profiles_by_plugin"
                        ].get(plugin_name),
                    },
                )
                rebuilt_cache[plugin_name] = candidate.cache
            self.unified_cache = rebuilt_cache

    async def register_plugin_parameters(self, plugin_name: str, schema: JSONDict) -> None:
        candidate = build_parameter_registration_candidate(plugin_name, schema)
        async with self.lock:
            if _record_registration(
                self.parameter_schema, self.unified_cache, plugin_name, candidate
            ):
                self._image_parameter_revision += 1
        self._logger.debug(
            "Registered and cached parameter schema for plugin '%s'.",
            plugin_name,
        )

    async def unregister_plugin_parameters(self, plugin_name: str) -> None:
        async with self.lock:
            self.parameter_schema["backends"].pop(plugin_name, None)
            self.parameter_schema["parameter_categories_by_plugin"].pop(plugin_name, None)
            if (
                self.parameter_schema["image_operation_profiles_by_plugin"].pop(plugin_name, None)
                is not None
            ):
                self._image_parameter_revision += 1
            self.unified_cache.pop(plugin_name, None)
            self._logger.debug("Unregistered parameter schema for plugin '%s'.", plugin_name)

    async def classify_parameters(
        self,
        plugin_name: str,
        parameters: JSONDict,
    ) -> tuple[JSONDict, JSONDict]:
        if not (plugin_name and parameters):
            return ({}, {})
        async with self.lock:
            plugin_cache = self.unified_cache.get(plugin_name, {})
            definitions: JSONDict = {}
            for name in parameters:
                parameter_info = plugin_cache.get(collapse_identifier(name))
                if parameter_info is not None:
                    definitions[name] = parameter_info["definition"]
            return classify_parameter_values(definitions, parameters)

    async def get_all_parameters_for_plugin(self, plugin_name: str) -> JSONDict:
        async with self.lock:
            return copy_json_dict(self.parameter_schema["backends"].get(plugin_name, {}))

    async def get_parameter_schema_snapshot(
        self,
        plugin_name: str,
    ) -> tuple[JSONDict, JSONDict] | None:
        async with self.lock:
            schema = self.parameter_schema["backends"].get(plugin_name)
            if schema is None:
                return None
            schema_copy = copy_json_dict(schema)
            plugin_categories = self.parameter_schema["parameter_categories_by_plugin"].get(
                plugin_name,
                {},
            )
            return (
                schema_copy,
                copy_used_parameter_categories(schema_copy, plugin_categories),
            )

    async def get_image_parameter_profile(
        self, plugin_name: str, profile_id: str
    ) -> ImageParameterProfile:
        identity = (plugin_name, profile_id)
        _, profiles = await self.get_image_parameter_profiles((identity,))
        result = profiles[identity]
        if isinstance(result, ValidationError):
            raise result
        return result

    async def get_image_parameter_profiles(
        self, identities: tuple[tuple[str, str], ...]
    ) -> tuple[int, dict[tuple[str, str], ImageParameterProfile | ValidationError]]:
        definitions_by_plugin: dict[str, JSONDict] = {}
        saved: dict[tuple[str, str], JSONValue] = {}
        outcomes: dict[tuple[str, str], ImageParameterProfile | ValidationError] = {}
        async with self.lock:
            revision = self._image_parameter_revision
            for plugin_name, profile_id in dict.fromkeys(identities):
                definitions = self.parameter_schema["backends"].get(plugin_name)
                profiles = self.parameter_schema["image_operation_profiles_by_plugin"].get(
                    plugin_name
                )
                identity = (plugin_name, profile_id)
                if definitions is None or not is_json_dict(profiles) or profile_id not in profiles:
                    outcomes[identity] = ValidationError(
                        "The requested image parameter profile is unavailable."
                    )
                    continue
                if plugin_name not in definitions_by_plugin:
                    definitions_by_plugin[plugin_name] = copy_json_dict(definitions)
                saved[identity] = copy_json_value(profiles[profile_id])
        for (plugin_name, profile_id), profile in saved.items():
            try:
                outcomes[(plugin_name, profile_id)] = resolve_image_parameter_profile(
                    definitions_by_plugin[plugin_name], profile_id, profile
                )
            except ValidationError as failure:
                outcomes[(plugin_name, profile_id)] = failure
        return revision, outcomes

    def is_current_image_parameter_profile(
        self, plugin_name: str, profile_id: str, fingerprint: str
    ) -> bool:
        definitions = self.parameter_schema["backends"].get(plugin_name)
        profiles = self.parameter_schema["image_operation_profiles_by_plugin"].get(plugin_name)
        if definitions is None or not is_json_dict(profiles) or profile_id not in profiles:
            return False
        try:
            current = resolve_image_parameter_profile(definitions, profile_id, profiles[profile_id])
        except ValidationError:
            return False
        return current.fingerprint == fingerprint
