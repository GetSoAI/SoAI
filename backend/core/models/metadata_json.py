"""SoAI - Confined bounded model JSON metadata reads [backend/core/models/metadata_json.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
from dataclasses import dataclass

from core.errors.exceptions import ValidationError
from core.files.file_identity import FileIdentity
from core.files.path_policy import (
    safe_join_relative_under_base,
    safe_join_relative_under_base_lexical,
)
from core.filesystem.open_files import open_regular_binary_no_symlink
from core.serialization.json_parsing import parse_json_value
from core.types.json import JSONValue

__all__ = ("ModelMetadataJSON", "read_model_metadata_json")


@dataclass(frozen=True, slots=True)
class ModelMetadataJSON:
    value: JSONValue
    identity: FileIdentity
    relative_path: str


def read_model_metadata_json(directory: str, relative_path: str) -> ModelMetadataJSON:
    max_bytes = 1048576
    safe_join_relative_under_base(
        base_path=directory,
        relative_path=relative_path,
        description="Model metadata",
        error_cls=ValidationError,
    )
    path = safe_join_relative_under_base_lexical(
        base_path=directory,
        relative_path=relative_path,
        description="Model metadata",
        error_cls=ValidationError,
    )
    with open_regular_binary_no_symlink(path, storage_root=directory) as stream:
        identity = FileIdentity.from_stat(os.fstat(stream.fileno()))
        contents = stream.read(max_bytes + 1)
        if len(contents) > max_bytes:
            raise ValidationError(
                "Model metadata exceeds its supported size. Select valid model metadata."
            )
        if not identity.matches_descriptor_snapshot(
            FileIdentity.from_stat(os.fstat(stream.fileno()))
        ) or not FileIdentity.from_stat(os.stat(path, follow_symlinks=False)).matches_path_snapshot(
            identity
        ):
            raise ValidationError(
                "Model metadata changed during inspection. Retry with stable model files."
            )
    try:
        text = contents.decode("utf-8", errors="strict")
    except UnicodeDecodeError as exception:
        raise ValidationError(
            "Model metadata contains invalid text. Select valid model metadata."
        ) from exception
    return ModelMetadataJSON(
        parse_json_value(text, reject_duplicate_keys=True), identity, relative_path
    )
