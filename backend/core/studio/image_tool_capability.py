"""SoAI - Studio image tool capability [backend/core/studio/image_tool_capability.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass

from core.media.image_contracts import ImageOperationDescriptor
from core.types.dict import FrozenJsonDict

__all__ = ("StudioImageToolCapability",)


@dataclass(frozen=True, slots=True)
class StudioImageToolCapability:
    model: str
    operation: ImageOperationDescriptor
    parameter_definitions: FrozenJsonDict
