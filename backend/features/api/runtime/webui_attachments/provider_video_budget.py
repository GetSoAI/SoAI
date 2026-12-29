"""SoAI - Request-wide provider video frame allocation [backend/features/api/runtime/webui_attachments/provider_video_budget.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.media.vision_encoded_allowance import (
    VisionEncodedAllowance,
    record_vision_encoded_allowance,
)
from core.media.vision_image_policy import VisionImagePolicy, record_vision_image_policies

if TYPE_CHECKING:
    from core.runtime.request_context import RequestContext
    from core.types.json import JSONDict
    from features.api.runtime.webui_attachments.provider_video_settings import (
        ProviderVideoSettings,
    )

    type ProviderVideoPosition = tuple[int, int]
    type _VideoIdentity = tuple[str, ...]

__all__ = (
    "ProviderVideoAllocation",
    "ProviderVideoImageAuthority",
    "build_provider_video_allocations",
    "build_provider_video_image_authority",
    "record_provider_video_image_authority",
)


@dataclass(frozen=True, slots=True)
class ProviderVideoAllocation:
    maximum_frames: int
    maximum_encoded_chars: int


@dataclass(frozen=True, slots=True)
class ProviderVideoImageAuthority:
    policies: tuple[VisionImagePolicy, ...]
    encoded_allowance: VisionEncodedAllowance


def build_provider_video_image_authority(
    allocation: ProviderVideoAllocation,
    policies: tuple[VisionImagePolicy, ...],
) -> ProviderVideoImageAuthority | None:
    if not policies:
        return None
    return ProviderVideoImageAuthority(
        policies,
        VisionEncodedAllowance(
            allocation.maximum_encoded_chars,
            tuple(policy.prepared_sha256 for policy in policies),
        ),
    )


def record_provider_video_image_authority(
    context: RequestContext | None,
    authority: ProviderVideoImageAuthority | None,
) -> None:
    if context is None or authority is None:
        return
    record_vision_image_policies(context.vision_image_policies, authority.policies)
    record_vision_encoded_allowance(context.vision_encoded_allowances, authority.encoded_allowance)


def _video_identity(part: JSONDict) -> _VideoIdentity | None:
    if part.get("preview_type") != "video":
        return None
    part_type = part.get("type")
    if part_type == "soai_file":
        attachment_id = part.get("attachment_id")
        if isinstance(attachment_id, str) and attachment_id:
            return ("file", attachment_id)
        return None
    if part_type == "soai_path":
        source_reference = part.get("source_reference")
        target_fingerprint = part.get("target_fingerprint")
        workspace_scope = part.get("workspace_scope")
        source_value = source_reference.get("value") if isinstance(source_reference, dict) else None
        fingerprint_value = (
            target_fingerprint.get("value") if isinstance(target_fingerprint, dict) else None
        )
        root = (
            workspace_scope.get("root_fingerprint") if isinstance(workspace_scope, dict) else None
        )
        if (
            isinstance(source_value, str)
            and isinstance(fingerprint_value, str)
            and isinstance(root, str)
        ):
            return ("path", root, source_value, fingerprint_value)
    return None


def _latest_video_positions(messages: list[JSONDict]) -> list[ProviderVideoPosition]:
    positions: dict[_VideoIdentity, ProviderVideoPosition] = {}
    for message_index, message in enumerate(messages):
        content = message.get("content")
        if not isinstance(content, list):
            continue
        for part_index, part in enumerate(content):
            if isinstance(part, dict) and (identity := _video_identity(part)) is not None:
                positions[identity] = (message_index, part_index)
    return sorted(positions.values(), reverse=True)


def build_provider_video_allocations(
    messages: list[JSONDict],
    settings: ProviderVideoSettings,
) -> dict[ProviderVideoPosition, ProviderVideoAllocation]:
    selected = _latest_video_positions(messages)[
        : min(settings.max_frames_per_request, settings.max_encoded_chars_per_request)
    ]
    if not selected:
        return {}
    base_frames, extra_frames = divmod(settings.max_frames_per_request, len(selected))
    base_chars, extra_chars = divmod(
        settings.max_encoded_chars_per_request,
        len(selected),
    )
    return {
        position: ProviderVideoAllocation(
            maximum_frames=base_frames + (1 if index < extra_frames else 0),
            maximum_encoded_chars=base_chars + (1 if index < extra_chars else 0),
        )
        for index, position in enumerate(selected)
    }
