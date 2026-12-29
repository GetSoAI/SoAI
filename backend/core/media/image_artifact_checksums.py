"""SoAI - Canonical image artifact checksum identity [backend/core/media/image_artifact_checksums.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.errors.exceptions import ValidationError
from core.serialization.sha256_hexdigest import is_canonical_sha256_hexdigest
from core.types.dict import FrozenJsonDict, freeze_json_dict
from core.types.json import JSONValue, is_json_dict
from core.validation.strings import require_canonical_trimmed_json_text

__all__ = ("decode_image_artifact_checksums",)


def decode_image_artifact_checksums(value: JSONValue) -> FrozenJsonDict:
    if not is_json_dict(value) or not value:
        raise ValidationError("Image artifact identity requires its accepted checksums.")
    for name, checksum in value.items():
        require_canonical_trimmed_json_text(
            name, error_message="Image artifact checksum name is invalid."
        )
        if not isinstance(checksum, str) or not is_canonical_sha256_hexdigest(checksum):
            raise ValidationError("Image artifact checksum is invalid.")
    return freeze_json_dict(value)
