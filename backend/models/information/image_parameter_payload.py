"""SoAI - Model image parameter snapshot projection [backend/models/information/image_parameter_payload.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.errors.exceptions import ConflictError, ValidationError
from core.media.image_descriptor_encoding import encode_image_model_descriptor
from core.models.image_operation_profiles import resolve_image_parameter_values
from core.models.image_parameter_profile import validate_image_parameter_profile
from core.models.protocols import ParameterManagerProtocol
from core.types.json import JSONDict
from models.capabilities.image_profile_resolution import (
    project_image_contract_error,
    resolve_model_image_descriptor,
)

__all__ = ("build_image_parameter_payload",)


async def build_image_parameter_payload(
    manager: ParameterManagerProtocol,
    plugin_name: str,
    model_info: JSONDict,
    saved_values: JSONDict,
) -> JSONDict:
    descriptor, error = resolve_model_image_descriptor(model_info)
    if error is not None:
        return {"image_parameter_error": error}
    if descriptor is None:
        return {}
    profiles: JSONDict = {}
    try:
        for operation in descriptor.operations:
            profile = await manager.get_image_parameter_profile(
                plugin_name, operation.parameter_profile_id
            )
            validate_image_parameter_profile(profile, operation)
            definitions = dict(profile.definitions)
            values = resolve_image_parameter_values(
                definitions, saved_values=saved_values, member_values={}, request_values={}
            )
            profiles[profile.profile_id] = {
                "operation": operation.operation,
                "fingerprint": profile.fingerprint,
                "definitions": definitions,
                "values": values,
            }
        for profile_id, entry in profiles.items():
            if not isinstance(entry, dict) or not manager.is_current_image_parameter_profile(
                plugin_name, profile_id, str(entry["fingerprint"])
            ):
                raise ConflictError("The image parameter schema changed. Refresh model settings.")
    except ValidationError as exception:
        return {"image_parameter_error": project_image_contract_error(exception)}
    return {
        "image_parameter_profiles": profiles,
        "image_descriptor": encode_image_model_descriptor(descriptor),
    }
