"""SoAI - Immutable Studio workspace publication authority [backend/core/studio/workspace_binding.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
from dataclasses import dataclass

from core.errors.exceptions import ValidationError
from core.files.file_identity import FileIdentity
from core.filesystem.path_coercion import coerce_path
from core.types.json import JSONDict, JSONValue, is_json_dict
from core.validation.strings import require_canonical_trimmed_json_text

__all__ = ("ImageWorkspaceBinding", "studio_can_project_files")


def studio_can_project_files(
    read_files: bool, current_workspace: JSONValue, accepted: ImageWorkspaceBinding | None
) -> bool:
    return read_files and accepted is not None and current_workspace == accepted.reference


@dataclass(frozen=True, slots=True)
class ImageWorkspaceBinding:
    reference: str
    root_path: str
    identity: FileIdentity

    def __post_init__(self) -> None:
        require_canonical_trimmed_json_text(
            self.reference, error_message="Image workspace reference is invalid."
        )
        coerce_path(self.reference)
        coerce_path(self.root_path)
        if not os.path.isabs(self.root_path) or os.path.normpath(self.root_path) != self.root_path:
            raise ValidationError("Image workspace root requires a canonical absolute path.")
        if not self.identity.is_directory:
            raise ValidationError("Image workspace authority requires a directory identity.")

    def to_dict(self) -> JSONDict:
        return {
            "reference": self.reference,
            "root_path": self.root_path,
            "identity": self.identity.to_dict(),
        }

    @classmethod
    def from_dict(cls, value: JSONValue) -> ImageWorkspaceBinding:
        if not is_json_dict(value) or set(value) != {"reference", "root_path", "identity"}:
            raise ValidationError("Image workspace binding fields are invalid.")
        root_path = value["root_path"]
        if not isinstance(root_path, str):
            raise ValidationError("Image workspace root must be text.")
        return cls(
            require_canonical_trimmed_json_text(
                value["reference"], error_message="Image workspace reference is invalid."
            ),
            coerce_path(root_path),
            FileIdentity.from_dict(value["identity"]),
        )
