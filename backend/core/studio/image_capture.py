"""SoAI - Studio input capture requests and outcomes [backend/core/studio/image_capture.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from core.studio.input_assets import validate_image_capture_policies, validate_image_capture_source
from core.validation.strict_numbers import require_non_negative_int_strict

if TYPE_CHECKING:
    from core.errors.exceptions import SoAIError
    from core.files.file_identity import FileIdentity
    from core.files.protocols_explorer import FileSystemRootScopeProtocol
    from core.studio.input_assets import ImageTaskAssets
    from core.studio.resource_budget import ImageCapturePolicy

__all__ = (
    "ImageCaptureOutcome",
    "ImageInputCaptureRequest",
    "ImageInputCaptureSource",
    "ImageInputPreparationResult",
)


@dataclass(frozen=True, slots=True)
class ImageInputCaptureSource:
    scope: FileSystemRootScopeProtocol
    virtual_path: str
    role: Literal["reference", "mask"]
    index: int
    expected_size: int | None = None
    expected_sha256: str | None = None
    expected_root: FileIdentity | None = None

    def __post_init__(self) -> None:
        validate_image_capture_source(
            self.virtual_path, self.expected_root, self.expected_size, self.expected_sha256
        )


@dataclass(frozen=True, slots=True)
class ImageInputCaptureRequest:
    sources: tuple[ImageInputCaptureSource, ...]
    policies: tuple[ImageCapturePolicy, ...]

    def __post_init__(self) -> None:
        validate_image_capture_policies(
            tuple((source.role, source.index) for source in self.sources), self.policies
        )

    @property
    def staging_bytes(self) -> int:
        return max(policy.maximum_total_bytes for policy in self.policies)


@dataclass(frozen=True, slots=True)
class ImageCaptureOutcome:
    assets: ImageTaskAssets
    policy: int

    def __post_init__(self) -> None:
        require_non_negative_int_strict(
            self.policy, error_message="Captured image policy index is invalid."
        )


@dataclass(frozen=True, slots=True)
class ImageInputPreparationResult:
    assets: ImageTaskAssets
    failure: SoAIError | None = None
