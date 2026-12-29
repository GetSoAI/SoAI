"""SoAI - Provider file projection for WebUI SoAI path attachments [backend/features/api/runtime/webui_attachments/soai_path_file_projection.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import os
from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING

from core.attachments.attachment_descriptor_snapshot import (
    close_attachment_descriptor_snapshot,
    load_attachment_descriptor_snapshot,
)
from core.concurrency.deadlines import MonotonicDeadline, deadline_after
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.errors.exceptions import InsufficientDiskSpaceError, ValidationError
from core.errors.external_service_exception import ExternalServiceError
from core.errors.public_projection import project_public_error
from core.files.content_errors import FileContentChangedError
from core.files.content_verification import require_descriptor_content
from core.files.descriptor_reading import read_descriptor_at
from core.files.document_type_detection import extract_extension, is_image_type
from core.files.file_mime_metadata import MIME_SAMPLE_BYTES
from core.files.mime_detection import detect_mime_type
from core.files.workspace_descriptor import open_workspace_file_descriptor
from core.media_preview.media_preview_classification import classify_mime_type_for_file_preview
from core.timing.constants import INTERACTIVE_TIMEOUT_SEC, YIELD_CONTROL_SEC
from core.validation.integers import is_strict_int
from core.workspaces.soai_path_part_fields import source_reference_value, target_fingerprint_value
from features.api.runtime.webui_attachments.provider_image_projection import (
    project_descriptor_image_for_provider,
    provider_image_source_byte_limit,
)
from features.api.runtime.webui_attachments.provider_text_rendering import (
    build_file_content_unavailable_text,
    build_missing_text_extraction_text,
)
from features.api.runtime.webui_attachments.soai_path_provider_text import (
    build_soai_path_file_content_text,
    build_soai_path_reference_text,
    build_soai_path_unavailable_text,
    require_soai_path_projection_str,
    resolve_optional_soai_path_title,
)
from features.api.runtime.webui_attachments.soai_path_tool_access import resolve_soai_path_reader
from features.api.runtime.webui_attachments.soai_path_workspace_resolution import (
    soai_path_tool_workspace_matches,
)

if TYPE_CHECKING:
    from core.attachments.attachment_descriptor_snapshot import (
        AttachmentDescriptorSnapshot,
    )
    from core.attachments.attachment_parse_classification import AttachmentParseOutcome
    from core.types.json import JSONDict
    from features.api.runtime.webui_attachments.projection_context import (
        WebuiAttachmentProjectionContext,
    )
    from features.api.runtime.webui_attachments.provider_video_budget import ProviderVideoAllocation

__all__ = ("project_soai_path_file_for_provider",)

READ_TIMEOUT_SEC_KEY = "SERVER.WEBUI.SOAI_LINKS.PROJECTION_READ_TIMEOUT_SEC"


def _unavailable_part(
    canonical: JSONDict, *, note: str = "Live target changed since attachment."
) -> list[JSONDict]:
    return [
        {
            "type": "text",
            "text": build_soai_path_unavailable_text(
                title=resolve_optional_soai_path_title(canonical),
                note=note,
            ),
        },
    ]


def _video_note(reason: str | None) -> list[JSONDict]:
    return [] if reason is None else [{"type": "text", "text": reason}]


@dataclass(frozen=True, slots=True)
class _VerifiedLinkedFile:
    part: JSONDict
    snapshot: AttachmentDescriptorSnapshot | None
    failure_reason: str | None = None
    reader: str | None = None


def _close_linked_snapshot(verified: _VerifiedLinkedFile | None) -> None:
    if verified is not None:
        close_attachment_descriptor_snapshot(verified.snapshot)


def _verify_linked_file(
    context: WebuiAttachmentProjectionContext,
    *,
    stored: JSONDict,
    effective_root: str,
    deadline: MonotonicDeadline,
) -> _VerifiedLinkedFile | None:
    virtual_path = source_reference_value(stored)
    title = virtual_path.rsplit("/", 1)[-1]
    opened = open_workspace_file_descriptor(effective_root, virtual_path, error_cls=ValidationError)
    try:
        expected_size = stored.get("size_bytes")
        if not is_strict_int(expected_size) or opened.size_bytes != expected_size:
            return None
        sample = read_descriptor_at(opened.descriptor, MIME_SAMPLE_BYTES, 0)
        mime_type = detect_mime_type(sample, filename=title) or "application/octet-stream"
        preview_type = classify_mime_type_for_file_preview(mime_type)
        canonical = {**stored, "title": title, "mime_type": mime_type, "preview_type": preview_type}
        image = is_image_type(mime_type, extract_extension(title))
        vision_native = context.vision_supported and (image or preview_type == "video")
        if (
            context.vision_supported
            and image
            and expected_size > provider_image_source_byte_limit(context.dependencies.config)
        ):
            return _VerifiedLinkedFile(
                part=canonical,
                snapshot=None,
                failure_reason="Image source exceeded the size limit.",
            )
        expected_digest = target_fingerprint_value(stored).removeprefix("sha256:")
        tool_access = context.soai_path_tool_access
        if (
            not vision_native
            and tool_access is not None
            and (reader := resolve_soai_path_reader(tool_access, canonical)) is not None
            and soai_path_tool_workspace_matches(context, effective_root=effective_root)
        ):
            require_descriptor_content(
                opened.descriptor,
                expected_size=expected_size,
                expected_sha256=expected_digest,
                deadline=deadline,
            )
            return _VerifiedLinkedFile(part=canonical, snapshot=None, reader=reader)
        snapshot = load_attachment_descriptor_snapshot(
            source_descriptor=opened.descriptor,
            filename=title,
            expected_size_bytes=expected_size,
            expected_sha256=expected_digest,
            storage_manager=context.dependencies.storage_manager,
            deadline=deadline,
        )
        return (
            _VerifiedLinkedFile(part=canonical, snapshot=snapshot) if snapshot is not None else None
        )
    except FileContentChangedError:
        return None
    finally:
        os.close(opened.descriptor)


async def project_soai_path_file_for_provider(
    context: WebuiAttachmentProjectionContext,
    *,
    canonical: JSONDict,
    effective_root: str,
    verification_deadline: MonotonicDeadline | None = None,
    video_allocation: ProviderVideoAllocation | None = None,
) -> list[JSONDict]:
    deadline = verification_deadline or deadline_after(float(INTERACTIVE_TIMEOUT_SEC))
    try:
        verified = await run_joined_thread_call(
            partial(
                _verify_linked_file,
                context,
                stored=canonical,
                effective_root=effective_root,
                deadline=deadline,
            ),
            admission_deadline=deadline,
            task_name="webui-soai-path-provider-verify",
            pool=context.dependencies.file_content_pool,
            retain_resources_until_complete=True,
            cancelled_result_cleanup=_close_linked_snapshot,
        )
    except (ExternalServiceError, InsufficientDiskSpaceError) as exception:
        return _unavailable_part(canonical, note=project_public_error(exception).message)
    if verified is None:
        return _unavailable_part(canonical)
    canonical = verified.part
    if verified.failure_reason is not None:
        return _unavailable_part(canonical, note=verified.failure_reason)
    snapshot = verified.snapshot
    if snapshot is None:
        return [
            {
                "type": "text",
                "text": build_soai_path_reference_text(canonical, reader=verified.reader),
            }
        ]
    image_shape_failure_reason: str | None = None
    video_parts: list[JSONDict] = []
    video_reason: str | None = None
    try:
        mime_type = require_soai_path_projection_str(canonical.get("mime_type"), field="mime_type")
        title = require_soai_path_projection_str(canonical.get("title"), field="title")
        image = is_image_type(mime_type, extract_extension(title))
        video = canonical.get("preview_type") == "video"
        if image and context.vision_supported:
            shaped = await project_descriptor_image_for_provider(
                descriptor=snapshot.descriptor,
                config=context.dependencies.config,
                resources=context.dependencies.vision_preparation,
                animation_budget=context.animation_budget,
                request_context=context.request_context,
            )
            if shaped.parts:
                return list(shaped.parts)
            image_shape_failure_reason = shaped.failure_reason
        content_identity = f"{target_fingerprint_value(canonical)}:{canonical.get('size_bytes')}"
        if video and context.vision_supported:
            if video_allocation is None:
                video_reason = "Video frames were omitted by the request projection limit."
            else:
                video_projection = await context.video_session.project_video(
                    content_identity=content_identity,
                    source_path=snapshot.temp_path,
                    allocation=video_allocation,
                    request_context=context.request_context,
                )
                video_parts = video_projection.copy_parts()
                video_reason = video_projection.reason

        async def classify_file() -> AttachmentParseOutcome:
            return await context.video_session.classify_snapshot(
                user_id=context.user_id,
                snapshot=snapshot,
                filename=title,
                mime_type=mime_type,
                max_chars=context.provider_text_char_budget,
                parse_timeout_sec=context.dependencies.config.get_float(READ_TIMEOUT_SEC_KEY),
            )

        outcome = (
            await context.video_session.classify_linked_video(
                content_identity=content_identity,
                classify=classify_file,
            )
            if video
            else await classify_file()
        )
    finally:
        close_attachment_descriptor_snapshot(snapshot)
        await asyncio.sleep(YIELD_CONTROL_SEC)
    if outcome.provider_text is not None and outcome.provider_text.strip():
        return [
            {
                "type": "text",
                "text": build_soai_path_file_content_text(
                    canonical,
                    outcome.provider_text.strip(),
                    truncated=bool(outcome.provider_text_truncated),
                ),
            },
            *video_parts,
            *_video_note(video_reason),
        ]
    header = build_soai_path_reference_text(canonical)
    if outcome.parse_state == "failed":
        return [
            {
                "type": "text",
                "text": build_file_content_unavailable_text(
                    header=header,
                    reason=outcome.parse_error,
                ),
            },
            *video_parts,
            *_video_note(video_reason),
        ]
    if image:
        image_note = image_shape_failure_reason
        if image_note is None and not context.vision_supported:
            image_note = "Model vision input is unavailable."
        return [
            {
                "type": "text",
                "text": build_soai_path_reference_text(
                    canonical,
                    note=image_note
                    or "Linked image is over the configured provider image size limit.",
                ),
            },
        ]
    return [
        {"type": "text", "text": build_missing_text_extraction_text(header=header)},
        *video_parts,
        *_video_note(video_reason),
    ]
