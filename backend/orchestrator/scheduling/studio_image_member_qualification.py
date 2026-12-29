"""SoAI - Studio member qualification against a consistent profile snapshot [backend/orchestrator/scheduling/studio_image_member_qualification.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.errors.exceptions import ValidationError
from core.media.image_quantization import (
    image_quantization_allows_operation,
    require_image_model_quantization,
)
from core.models.model_info_fields import coerce_plugin_name
from core.openai.capability_requirements import resolve_image_operation_requirements
from core.studio.task_projection import project_studio_image_reason
from core.validation.boolean_coercion import coerce_bool_with_default
from orchestrator.image_candidate_contracts import (
    build_image_capture_candidate,
    require_image_candidate_profile,
    resolve_local_image_candidate_contract,
)
from orchestrator.scheduling.plugin_requirements import evaluate_model_requirements

if TYPE_CHECKING:
    from core.media.image_contracts import ImageOperation, ImageOperationDescriptor
    from core.models.protocols import ParameterManagerProtocol
    from core.studio.capture_candidate import ImageCaptureCandidate
    from core.types.json import JSONDict
    from orchestrator.image_candidate_contracts import LocalImageCandidateContract

    type _MemberResolution = dict[ImageOperation, ImageCaptureCandidate | str]

__all__ = ("qualify_studio_image_members",)


@dataclass(frozen=True, slots=True)
class _MemberQualification:
    resolutions: _MemberResolution
    contract: LocalImageCandidateContract | None
    eligible: tuple[ImageOperationDescriptor, ...]


def _prepare_member(
    universal_id: str,
    information: JSONDict | None,
    discovery_issue: str | None,
    operations: tuple[ImageOperation, ...],
) -> _MemberQualification:
    if information is None:
        return _MemberQualification(dict.fromkeys(operations, "model_unavailable"), None, ())
    try:
        quantization = require_image_model_quantization(information)
    except ValidationError:
        return _MemberQualification(dict.fromkeys(operations, "image_contract_invalid"), None, ())
    if information.get("local_image_execution") is None:
        return _MemberQualification(
            {
                operation: (
                    discovery_issue or "image_model_not_local"
                    if image_quantization_allows_operation(quantization, operation)
                    else "image_operation_unsupported"
                )
                for operation in operations
            },
            None,
            (),
        )
    if (
        not coerce_bool_with_default(information.get("is_enabled"), default=True, strict=True)
        or information.get("status", "active") != "active"
        or coerce_plugin_name(information) is None
    ):
        return _MemberQualification(dict.fromkeys(operations, "model_unavailable"), None, ())
    try:
        contract = resolve_local_image_candidate_contract(universal_id, information)
    except ValidationError as failure:
        return _MemberQualification(
            dict.fromkeys(
                operations, project_studio_image_reason(failure, default="image_contract_invalid")
            ),
            None,
            (),
        )
    resolved: _MemberResolution = dict.fromkeys(operations, "image_operation_unsupported")
    eligible: list[ImageOperationDescriptor] = []
    for operation in contract.descriptor.operations:
        if operation.operation not in operations or not image_quantization_allows_operation(
            quantization, operation.operation
        ):
            continue
        capabilities, modalities = resolve_image_operation_requirements(operation.operation)
        if not evaluate_model_requirements(
            model_info=information,
            capabilities=capabilities,
            modalities=modalities,
            image_descriptor=contract.descriptor,
        ).meets:
            resolved[operation.operation] = "model_unsupported"
            continue
        eligible.append(operation)
    return _MemberQualification(resolved, contract, tuple(eligible))


async def qualify_studio_image_members(
    parameters: ParameterManagerProtocol,
    members: tuple[str, ...],
    records: dict[str, JSONDict],
    discovery_issues: dict[str, str],
    operations: tuple[ImageOperation, ...],
    expected_profile_revision: int,
) -> dict[str, _MemberResolution] | None:
    qualified = {
        member: _prepare_member(
            member, records.get(member), discovery_issues.get(member), operations
        )
        for member in members
    }
    identities = tuple(
        dict.fromkeys(
            (prepared.contract.plugin_name, operation.parameter_profile_id)
            for prepared in qualified.values()
            if prepared.contract is not None
            for operation in prepared.eligible
        )
    )
    revision, profiles = await parameters.get_image_parameter_profiles(identities)
    if revision != expected_profile_revision:
        return None
    for prepared in qualified.values():
        contract = prepared.contract
        if contract is None:
            continue
        for operation in prepared.eligible:
            profile = profiles[(contract.plugin_name, operation.parameter_profile_id)]
            try:
                validated = require_image_candidate_profile(profile, operation)
            except ValidationError as failure:
                prepared.resolutions[operation.operation] = project_studio_image_reason(
                    failure, default="image_request_invalid"
                )
                continue
            prepared.resolutions[operation.operation] = build_image_capture_candidate(
                contract, operation, validated
            )
    return {member: prepared.resolutions for member, prepared in qualified.items()}
