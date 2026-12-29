"""SoAI - Image input adoption and release facts [backend/core/studio/input_assets.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from core.errors.exceptions import SoAIError, ValidationError
from core.files.content_errors import FileContentChangedError
from core.files.file_identity import FileIdentity
from core.media.image_contracts import ImageEditIntent, ImageUpscaleIntent
from core.media.image_input_snapshot import (
    ImageInputSnapshot,
    validate_image_input_order,
    validate_image_input_presence,
)
from core.serialization.sha256_hexdigest import is_canonical_sha256_hexdigest
from core.types.json import JSONDict, JSONValue, is_json_dict
from core.validation.record_fields import (
    require_bool,
    require_int,
    require_json_list,
    require_non_empty_str,
)
from core.validation.strict_numbers import require_non_negative_int_strict

if TYPE_CHECKING:
    from core.files.commit_receipt import FileCommitReceipt
    from core.media.image_contracts import ImageRequest
    from core.studio.resource_budget import ImageCapturePolicy

__all__ = (
    "ImageTaskAssets",
    "validate_image_capture_source",
    "validate_image_release_result",
    "validate_image_capture_policies",
)


def validate_image_capture_source(
    virtual_path: str,
    expected_root: FileIdentity | None,
    expected_size: int | None,
    expected_sha256: str | None,
) -> None:
    if expected_root is not None and not expected_root.is_directory:
        raise ValidationError("Expected image source root must be a directory identity.")
    require_non_empty_str(virtual_path, label="virtual_path", build_error=ValidationError)
    if expected_size is not None:
        require_non_negative_int_strict(
            expected_size, error_message="Expected image size must be nonnegative."
        )
    if expected_sha256 is not None and not is_canonical_sha256_hexdigest(expected_sha256):
        raise ValidationError("Expected image content hash must be canonical SHA-256.")


def validate_image_release_result(
    complete: bool, failure: SoAIError | None, released: frozenset[int] = frozenset()
) -> None:
    require_bool(complete, label="complete", build_error=ValidationError)
    if complete != (failure is None):
        raise ValidationError("Private image release must retain its unresolved failure.")
    for index in released:
        require_non_negative_int_strict(
            index, error_message="Released image content index is invalid."
        )


@dataclass(frozen=True, slots=True)
class ImageTaskAssets:
    inputs: tuple[ImageInputSnapshot, ...]
    released_originals: frozenset[int] = frozenset()
    released_execution_copies: frozenset[int] = frozenset()

    def __post_init__(self) -> None:
        validate_image_input_order(
            tuple((snapshot.role, snapshot.index) for snapshot in self.inputs)
        )
        owned_paths: set[tuple[str, str]] = set()
        owned_files: list[FileIdentity] = []
        for snapshot in self.inputs:
            if snapshot.role == "mask":
                if (snapshot.source_geometry, snapshot.execution_geometry) != (
                    self.inputs[0].source_geometry,
                    self.inputs[0].execution_geometry,
                ):
                    raise ValidationError("Image mask dimensions must match reference zero.")
            for receipt in (snapshot.original, snapshot.execution_copy):
                if receipt is None:
                    continue
                path = (receipt.root_path, receipt.relative_path)
                if path in owned_paths or any(
                    identity.matches_file_object(receipt.file_identity) for identity in owned_files
                ):
                    raise ValidationError("Image input snapshots must own independent content.")
                owned_paths.add(path)
                owned_files.append(receipt.file_identity)
        for index in self.released_originals | self.released_execution_copies:
            require_int(index, label="released input", minimum=0, build_error=ValidationError)
            if index >= len(self.inputs):
                raise ValidationError("Released image input is outside its accepted asset set.")
        if any(
            self.inputs[index].execution_copy is None for index in self.released_execution_copies
        ):
            raise ValidationError("Image execution-copy release has no owned content.")

    @property
    def owned_receipts(self) -> tuple[FileCommitReceipt, ...]:
        return tuple(
            receipt
            for index, snapshot in enumerate(self.inputs)
            for receipt, released in (
                (snapshot.original, self.released_originals),
                (snapshot.execution_copy, self.released_execution_copies),
            )
            if receipt is not None and index not in released
        )

    def validate_request(self, requested: ImageRequest) -> None:
        if isinstance(requested, ImageEditIntent):
            references = requested.references
            expected_sources = (
                *references,
                *((requested.mask,) if requested.mask is not None else ()),
            )
        elif isinstance(requested, ImageUpscaleIntent):
            references = (requested.source,)
            expected_sources = references
        else:
            references = ()
            expected_sources = ()
        if len(self.inputs) != len(expected_sources):
            raise ValidationError("Accepted image inputs differ from the requested source set.")
        for index, (snapshot, source) in enumerate(zip(self.inputs, expected_sources, strict=True)):
            if snapshot.role != ("reference" if index < len(references) else "mask"):
                raise ValidationError(
                    "Accepted image input roles differ from their requested order."
                )
            if (
                source.expected_sha256 is not None
                and snapshot.original.sha256_hex != source.expected_sha256
            ):
                raise FileContentChangedError(
                    "An image input no longer matches its requested content."
                )

    def to_dict(self) -> JSONDict:
        return {
            "inputs": [snapshot.to_dict() for snapshot in self.inputs],
            "released_originals": sorted(self.released_originals),
            "released_execution_copies": sorted(self.released_execution_copies),
        }

    @classmethod
    def from_dict(cls, value: JSONValue) -> ImageTaskAssets:
        if not is_json_dict(value) or set(value) != {
            "inputs",
            "released_originals",
            "released_execution_copies",
        }:
            raise ValidationError("Image task asset fields are invalid.")
        inputs = require_json_list(value["inputs"], label="inputs", build_error=ValidationError)
        originals = _release_indices(value["released_originals"])
        copies = _release_indices(value["released_execution_copies"])
        return cls(tuple(ImageInputSnapshot.from_dict(item) for item in inputs), originals, copies)


def _release_indices(value: JSONValue) -> frozenset[int]:
    entries = require_json_list(value, label="released inputs", build_error=ValidationError)
    indices = tuple(
        require_int(entry, label="released input", minimum=0, build_error=ValidationError)
        for entry in entries
    )
    if len(set(indices)) != len(indices):
        raise ValidationError("Image input release facts must be unique.")
    return frozenset(indices)


def validate_image_capture_policies(
    inputs: tuple[tuple[Literal["reference", "mask"], int], ...],
    policies: tuple[ImageCapturePolicy, ...],
) -> None:
    constraints = tuple(policy.constraints for policy in policies)
    if not constraints or len(set(constraints)) != len(constraints):
        raise ValidationError("Image capture requires distinct ordered input policies.")
    for policy in constraints:
        validate_image_input_presence(policy, inputs)
