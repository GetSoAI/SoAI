"""SoAI - Trusted local image producer qualification [backend/orchestrator/image_execution_qualification.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING

from core.errors.exceptions import (
    ConfigurationError,
    ServiceUnavailableError,
    SoAIError,
    ValidationError,
)
from core.media.image_capability_inspection import (
    ImageDiscoveryVariantEvidence,
    read_image_discovery_variant_evidence,
)
from core.media.image_local_execution import LocalImageExecutionDeclaration
from core.media.image_quantization import image_quantization_device_failure
from core.media.image_request_errors import (
    build_image_request_validation_error,
    build_image_service_unavailable_error,
)
from core.models.provider_backing import is_provider_backed_model
from core.models.source_identifier import require_source_model_id
from core.plugins.backend_variant_ids import AUTO_BACKEND_VARIANT_ID, normalize_backend_variant_id
from core.plugins.backend_variant_status import read_installed_backend_variant_id
from core.plugins.protocols import PluginManagerProtocol
from core.plugins.protocols_instance import PluginInstanceProtocol
from core.studio.image_execution import ImageExecutionRecord
from core.studio.image_execution_snapshot import ImageExecutionSnapshot
from core.types.json import JSONDict, JSONValue
from core.validation.integers import is_strict_int

if TYPE_CHECKING:
    from core.media.image_quantization import ImageQuantizationRequirements

__all__ = (
    "borrow_unchanged_image_worker",
    "image_discovery_variant_failure",
    "IMAGE_BACKEND_AVAILABILITY_REASONS",
    "require_local_image_execution_declaration",
    "resolve_image_backend_variant",
    "resolve_image_device_failures",
    "validate_local_image_runtime_status",
    "validate_local_image_worker",
)

IMAGE_BACKEND_AVAILABILITY_REASONS = frozenset(
    {"image_backend_not_installed", "image_backend_unavailable"}
)


def image_discovery_variant_failure(
    evidence: ImageDiscoveryVariantEvidence | None, variant: str
) -> ServiceUnavailableError | None:
    if evidence is not None and not evidence.supports(variant):
        return build_image_service_unavailable_error(
            "The image model was inspected for a different backend or its inspection is missing. Rediscover the model after backend setup, then retry.",
            reason="image_contract_changed",
        )
    return None


async def resolve_image_backend_variant(
    manager: PluginManagerProtocol,
    plugin_name: str,
    checked: dict[str, str | SoAIError],
) -> str | SoAIError:
    if plugin_name in checked:
        return checked[plugin_name]
    try:
        status = await manager.get_installed_backend_variant(plugin_name)
    except ServiceUnavailableError:
        status = {"installed_variant_resolution": "unavailable"}
    resolution = status.get("installed_variant_resolution")
    variant = normalize_backend_variant_id(status.get("installed_variant_id"))
    result: str | SoAIError
    if resolution == "not_installed" or (
        resolution != "unavailable" and status.get("backend_installed") is False
    ):
        result = build_image_service_unavailable_error(
            "The image model's plugin backend is not installed. Install the backend, then submit again.",
            reason="image_backend_not_installed",
        )
    elif resolution == "resolved" and variant is not None and variant != AUTO_BACKEND_VARIANT_ID:
        result = variant
    elif resolution is None:
        result = build_image_request_validation_error(
            "The installed image backend variant could not be verified. Check the plugin installation and submit again.",
            reason="image_contract_invalid",
        )
    else:
        result = build_image_service_unavailable_error(
            "Image backend verification is temporarily unavailable. Wait for plugin setup or recovery to finish, then retry.",
            reason="image_backend_unavailable",
        )
    checked[plugin_name] = result
    return result


async def resolve_image_device_failures(
    manager: PluginManagerProtocol,
    quantized: dict[str, tuple[str, ImageQuantizationRequirements]],
) -> dict[str, ServiceUnavailableError]:
    if not quantized:
        return {}
    bindings: JSONDict = {}
    unavailable_bindings: set[str] = set()
    for plugin in sorted({name for name, _requirements in quantized.values()}):
        try:
            bindings[plugin] = (await manager.get_plugin_configuration(plugin)).get("GPU_BINDING")
        except (ServiceUnavailableError, ValidationError):
            unavailable_bindings.add(plugin)
    try:
        inventory = await manager.dependencies.infrastructure.hw_manager.get_system_info(
            components=["gpu"], cache=False, include_gpu_capabilities=False
        )
    except ServiceUnavailableError:
        inventory = {}
    failures: dict[str, ServiceUnavailableError] = {}
    for member, (plugin, requirements) in quantized.items():
        reason = (
            "image_backend_unavailable"
            if inventory and plugin in unavailable_bindings
            else image_quantization_device_failure(requirements, bindings.get(plugin), inventory)
        )
        if reason is not None:
            failures[member] = build_image_service_unavailable_error(
                "The selected GPU could not be qualified for this image variant. Check the backend GPU binding and image format requirements.",
                reason=reason,
            )
    return failures


def require_local_image_execution_declaration(
    model_info: JSONDict, expected: ImageExecutionSnapshot | None = None
) -> LocalImageExecutionDeclaration:
    if model_info.get("local_image_execution") is None:
        raise build_image_request_validation_error(
            "The selected model is not a local image model. Choose one of the image models listed in the Studio image context.",
            reason="image_model_not_local",
        )
    try:
        declaration = LocalImageExecutionDeclaration.from_dict(
            model_info.get("local_image_execution")
        )
    except ValidationError as exception:
        raise build_image_request_validation_error(
            "The model has no valid qualified local image runtime. Update its plugin and rediscover the model, or select another local image model.",
            reason="image_contract_invalid",
        ) from exception
    try:
        source_model_id = require_source_model_id(model_info)
    except ConfigurationError as exception:
        raise build_image_request_validation_error(
            "The local image model has no valid source identity. Rediscover the model, or update its plugin and submit again.",
            reason="image_contract_invalid",
        ) from exception
    if is_provider_backed_model(model_info):
        raise build_image_request_validation_error(
            "The model's provider identity conflicts with its local image declaration. Rediscover the model or select another local image model.",
            reason="image_contract_invalid",
        )
    if expected is None:
        return declaration
    if (
        declaration.artifact_revision != expected.artifact_revision
        or declaration.artifact_checksums != expected.artifact_checksums
        or declaration.pipeline_implementation != expected.pipeline_implementation
        or model_info.get("universal_id") != expected.universal_id
        or source_model_id != expected.source_model_id
    ):
        raise build_image_request_validation_error(
            "The accepted image artifact or pipeline changed. Submit a new request using the current model.",
            reason="image_contract_changed",
        )
    return declaration


def validate_local_image_runtime_status(
    model_info: JSONDict, execution: ImageExecutionRecord, status: JSONDict
) -> None:
    declaration = require_local_image_execution_declaration(model_info, execution.snapshot)
    discovery_failure = image_discovery_variant_failure(
        read_image_discovery_variant_evidence(model_info), execution.snapshot.installed_variant
    )
    if discovery_failure is not None:
        raise discovery_failure
    if (
        status.get("local_image_execution") != declaration.to_dict()
        or status.get("local_image_model") != require_source_model_id(model_info)
        or read_installed_backend_variant_id(status) != execution.snapshot.installed_variant
    ):
        raise build_image_request_validation_error(
            "The loaded image runtime no longer matches the accepted model, artifact, pipeline or installed variant. Reload the model and submit a new request.",
            reason="image_contract_changed",
        )


@asynccontextmanager
async def borrow_unchanged_image_worker(
    manager: PluginManagerProtocol, plugin_name: str
) -> AsyncGenerator[tuple[PluginInstanceProtocol, JSONValue]]:
    async with manager.borrow_model_catalog_plugin(plugin_name) as plugin:
        generation = manager.describe_worker_ownership(plugin_name).get("worker_generation")
        yield plugin, generation
        if manager.describe_worker_ownership(plugin_name).get("worker_generation") != generation:
            raise build_image_request_validation_error(
                "The image runtime was replaced while the prompt was checked. Submit again.",
                reason="image_contract_changed",
            )


def validate_local_image_worker(
    manager: PluginManagerProtocol, plugin_name: str, execution: ImageExecutionRecord
) -> None:
    ownership = manager.describe_worker_ownership(plugin_name)
    generation = ownership.get("worker_generation")
    if not is_strict_int(generation) or generation != execution.snapshot.lifecycle_epoch:
        raise build_image_request_validation_error(
            "The image runtime was replaced before invocation. Reload the model and submit a new request.",
            reason="image_contract_changed",
        )
