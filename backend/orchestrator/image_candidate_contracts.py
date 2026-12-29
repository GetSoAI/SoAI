"""SoAI - Image candidate descriptor and parameter profile authority [backend/orchestrator/image_candidate_contracts.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.errors.exceptions import ConflictError, ValidationError
from core.media.image_contracts import ImageModelDescriptor, ImageOperationDescriptor
from core.media.image_descriptor_decoding import require_image_model_descriptor
from core.media.image_execution_binding import ImageExecutionBinding, image_descriptor_fingerprint
from core.media.image_request_errors import build_image_request_validation_error
from core.models.image_parameter_profile import (
    ImageParameterProfile,
    validate_image_parameter_profile,
)
from core.models.model_info_fields import coerce_plugin_name
from core.orchestrator.protocols_queue import OrchestratorQueueProtocol
from core.studio.capture_candidate import ImageCaptureCandidate
from core.types.json import JSONDict
from orchestrator.image_execution_qualification import require_local_image_execution_declaration

if TYPE_CHECKING:
    from core.media.image_contracts import ImageOperation
    from core.media.image_local_execution import LocalImageExecutionDeclaration

__all__ = (
    "ImageCandidateDescriptor",
    "build_image_capture_candidate",
    "require_image_candidate_profile",
    "LocalImageCandidateContract",
    "resolve_image_candidate_descriptor",
    "resolve_image_candidate_profile",
    "resolve_image_capture_candidate",
    "resolve_local_image_candidate_contract",
    "select_image_candidate_operation",
)


@dataclass(frozen=True, slots=True)
class ImageCandidateDescriptor:
    operation: ImageOperationDescriptor
    fingerprint: str


@dataclass(frozen=True, slots=True)
class LocalImageCandidateContract:
    universal_id: str
    plugin_name: str
    declaration: LocalImageExecutionDeclaration
    descriptor: ImageModelDescriptor
    fingerprint: str


def select_image_candidate_operation(
    descriptor: ImageModelDescriptor, operation: ImageOperation
) -> ImageOperationDescriptor:
    selected = next(
        (entry for entry in descriptor.operations if entry.operation == operation), None
    )
    if selected is None:
        raise build_image_request_validation_error(
            "The model does not declare the requested image operation. Select a model that supports it."
        )
    return selected


def resolve_image_candidate_descriptor(
    model_info: JSONDict, operation: ImageOperation
) -> ImageCandidateDescriptor:
    descriptor = require_image_model_descriptor(model_info.get("image_descriptor"))
    return ImageCandidateDescriptor(
        select_image_candidate_operation(descriptor, operation),
        image_descriptor_fingerprint(descriptor),
    )


async def resolve_image_candidate_profile(
    queue: OrchestratorQueueProtocol,
    plugin_name: str,
    selected: ImageOperationDescriptor,
) -> ImageParameterProfile:
    try:
        profile = await queue.orchestrator_deps.param_manager.get_image_parameter_profile(
            plugin_name, selected.parameter_profile_id
        )
    except ValidationError as exception:
        return require_image_candidate_profile(exception, selected)
    return require_image_candidate_profile(profile, selected)


def require_image_candidate_profile(
    profile: ImageParameterProfile | ValidationError, selected: ImageOperationDescriptor
) -> ImageParameterProfile:
    if isinstance(profile, ValidationError):
        raise build_image_request_validation_error(
            "The requested image parameter profile is unavailable. Reload the plugin and rediscover the model, then retry.",
            reason="image_profile_unavailable",
        ) from profile
    try:
        validate_image_parameter_profile(profile, selected)
    except ValidationError as exception:
        raise build_image_request_validation_error(
            "The image descriptor and parameter profile disagree. Update the plugin and rediscover the model.",
            reason="image_contract_invalid",
        ) from exception
    return profile


def resolve_local_image_candidate_contract(
    universal_id: str, model_info: JSONDict
) -> LocalImageCandidateContract:
    declaration = require_local_image_execution_declaration(model_info)
    if model_info.get("universal_id") != universal_id:
        raise build_image_request_validation_error(
            "The image model identity changed. Rediscover the model and retry.",
            reason="image_contract_changed",
        )
    descriptor = require_image_model_descriptor(model_info.get("image_descriptor"))
    plugin_name = coerce_plugin_name(model_info)
    if plugin_name is None:
        raise build_image_request_validation_error(
            "The image model has no plugin identity. Rediscover the model."
        )
    return LocalImageCandidateContract(
        universal_id, plugin_name, declaration, descriptor, image_descriptor_fingerprint(descriptor)
    )


async def resolve_image_capture_candidate(
    queue: OrchestratorQueueProtocol,
    contract: LocalImageCandidateContract,
    operation: ImageOperationDescriptor,
) -> ImageCaptureCandidate:
    profile = await resolve_image_candidate_profile(queue, contract.plugin_name, operation)
    if not queue.orchestrator_deps.param_manager.is_current_image_parameter_profile(
        contract.plugin_name, profile.profile_id, profile.fingerprint
    ):
        raise ConflictError(
            "The image parameter profile changed during resolution. Retry the request."
        )
    return build_image_capture_candidate(contract, operation, profile)


def build_image_capture_candidate(
    contract: LocalImageCandidateContract,
    operation: ImageOperationDescriptor,
    profile: ImageParameterProfile,
) -> ImageCaptureCandidate:
    return ImageCaptureCandidate(
        contract.universal_id,
        contract.plugin_name,
        operation,
        ImageExecutionBinding(
            operation.operation, profile.profile_id, contract.fingerprint, profile.fingerprint
        ),
        contract.declaration,
        profile,
    )
