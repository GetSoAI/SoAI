"""SoAI - Model image declaration resolution [backend/models/capabilities/image_profile_resolution.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.errors.exceptions import ValidationError
from core.errors.public_projection import project_public_exception
from core.media.image_contracts import ImageModelDescriptor
from core.media.image_descriptor_decoding import decode_image_model_descriptor
from core.types.json import JSONDict

__all__ = ("resolve_model_image_descriptor", "project_image_contract_error")


def project_image_contract_error(exception: ValidationError) -> JSONDict:
    exception.code = "model_image_contract_invalid"
    exception.public_message = (
        "The model declares an invalid image contract. "
        "Update its plugin and rediscover the model."
    )
    exception.public_param = "image_descriptor"
    return project_public_exception(exception).to_dict()


def resolve_model_image_descriptor(
    model_data: JSONDict,
) -> tuple[ImageModelDescriptor | None, JSONDict | None]:
    if "image_descriptor" not in model_data:
        return None, None
    try:
        return decode_image_model_descriptor(model_data["image_descriptor"]), None
    except ValidationError as exception:
        return None, project_image_contract_error(exception)
