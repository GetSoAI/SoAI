"""SoAI - Provider projection for WebUI file attachments [backend/features/api/runtime/webui_attachments/file_projection.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.attachments.attachment_content_validation import (
    validate_soai_file_content_part,
)
from core.attachments.attachment_descriptor_snapshot import (
    close_attachment_descriptor_snapshot,
    load_physical_attachment_snapshot,
)
from core.attachments.physical_attachment_files import (
    load_soai_file_attachment,
    load_soai_file_record,
)
from core.errors.exceptions import InsufficientDiskSpaceError, ValidationError
from core.errors.external_service_exception import ExternalServiceError
from core.errors.public_projection import project_public_error
from core.files.managed_storage_errors import FileStorageSecurityError
from features.api.runtime.webui_attachments.physical_file_text_projection import (
    file_content_header,
    file_identity_available,
    pending_file_text_part,
    ready_file_text_part,
)
from features.api.runtime.webui_attachments.provider_image_projection import (
    project_descriptor_image_for_provider,
    provider_image_source_byte_limit,
)
from features.api.runtime.webui_attachments.provider_text_rendering import (
    build_file_content_unavailable_text,
    build_missing_text_extraction_text,
)

if TYPE_CHECKING:
    from core.files.database_types import FileCatalogRecordWithPath
    from core.types.json import JSONDict
    from features.api.runtime.webui_attachments.projection_context import (
        WebuiAttachmentProjectionContext,
    )
    from features.api.runtime.webui_attachments.provider_video_budget import ProviderVideoAllocation

__all__ = ("project_soai_file_for_provider",)

_VALID_PARSE_STATES = frozenset(("pending", "ready", "failed"))


def _require_parse_state(attachment: JSONDict) -> str:
    parse_state = attachment.get("parse_state")
    if not isinstance(parse_state, str) or parse_state not in _VALID_PARSE_STATES:
        raise ValidationError("SoAI file attachment parse_state is invalid.")
    return parse_state


def _unavailable_part(attachment: JSONDict, *, reason: str) -> list[JSONDict]:
    return [
        {
            "type": "text",
            "text": build_file_content_unavailable_text(
                header=file_content_header(attachment),
                reason=reason,
            ),
        },
    ]


def _video_note(reason: str | None) -> list[JSONDict]:
    if reason is None:
        return []
    return [{"type": "text", "text": reason}]


async def _identity_unavailable_part(
    context: WebuiAttachmentProjectionContext,
    *,
    record: FileCatalogRecordWithPath,
    attachment: JSONDict,
) -> list[JSONDict] | None:
    try:
        if await file_identity_available(context, record=record, attachment=attachment):
            return None
    except (ExternalServiceError, InsufficientDiskSpaceError) as exception:
        return _unavailable_part(attachment, reason=project_public_error(exception).message)
    except TimeoutError:
        return _unavailable_part(
            attachment,
            reason="File verification is temporarily unavailable. Retry this attachment read.",
        )
    return _unavailable_part(attachment, reason="Attachment file is unavailable.")


async def project_soai_file_for_provider(
    context: WebuiAttachmentProjectionContext,
    *,
    part: JSONDict,
    video_allocation: ProviderVideoAllocation | None = None,
) -> list[JSONDict]:
    canonical_part = validate_soai_file_content_part(part)
    attachment = await load_soai_file_attachment(
        context.dependencies.database_conversation_attachments,
        conv_id=context.conv_id,
        user_id=context.user_id,
        part=canonical_part,
    )
    if attachment is None:
        return _unavailable_part(canonical_part, reason="Attachment is unavailable.")
    record = await load_soai_file_record(
        context.dependencies.database_files,
        user_id=context.user_id,
        attachment=attachment,
    )
    if record is None:
        return _unavailable_part(attachment, reason="Attachment file is unavailable.")
    parse_state = _require_parse_state(attachment)
    provider_text = attachment.get("provider_text")
    preview_type = attachment.get("preview_type")
    image_allowed = preview_type == "image" and attachment.get("vision_input_allowed") is not False
    project_image = image_allowed and context.vision_supported
    if project_image and record["size_bytes"] > provider_image_source_byte_limit(
        context.dependencies.config
    ):
        if (
            parse_state != "ready"
            or not isinstance(provider_text, str)
            or not provider_text.strip()
        ):
            return _unavailable_part(attachment, reason="Image source exceeded the size limit.")
        project_image = False
    model_vision_unavailable = image_allowed and not context.vision_supported
    project_video = preview_type == "video" and context.vision_supported
    pending_text = parse_state == "pending" and not model_vision_unavailable
    snapshot = None
    try:
        if project_image or (project_video and video_allocation is not None) or pending_text:
            snapshot = await load_physical_attachment_snapshot(
                context.storage_root,
                file_content_pool=context.dependencies.file_content_pool,
                storage_manager=context.dependencies.storage_manager,
                record=record,
                attachment=attachment,
            )
            if snapshot is None:
                return _unavailable_part(attachment, reason="Attachment file content changed.")
        else:
            unavailable = await _identity_unavailable_part(
                context, record=record, attachment=attachment
            )
            if unavailable is not None:
                return unavailable

        shape_failure_reason: str | None = None
        if project_image and snapshot is not None:
            shaped = await project_descriptor_image_for_provider(
                descriptor=snapshot.descriptor,
                camera_origin=attachment.get("upload_origin") == "composer_camera",
                config=context.dependencies.config,
                resources=context.dependencies.vision_preparation,
                animation_budget=context.animation_budget,
                request_context=context.request_context,
            )
            if shaped.parts:
                return list(shaped.parts)
            shape_failure_reason = shaped.failure_reason

        text_part: JSONDict
        if (
            isinstance(provider_text, str)
            and provider_text.strip()
            and (parse_state == "ready" or project_image)
        ):
            text_part = ready_file_text_part(
                context, attachment=attachment, provider_text=provider_text
            )
        elif parse_state == "failed":
            text_part = _unavailable_part(
                attachment, reason=str(attachment.get("parse_error") or "")
            )[0]
        else:
            if model_vision_unavailable:
                return _unavailable_part(attachment, reason="Model vision input is unavailable.")
            if shape_failure_reason is not None:
                return _unavailable_part(attachment, reason=shape_failure_reason)
            if pending_text and snapshot is not None:
                text_part = await pending_file_text_part(
                    context, snapshot=snapshot, attachment=attachment
                )
            else:
                text_part = {
                    "type": "text",
                    "text": build_missing_text_extraction_text(
                        header=file_content_header(attachment)
                    ),
                }

        if not project_video:
            return [text_part]
        if video_allocation is None or snapshot is None:
            return [
                text_part,
                *_video_note("Video frames were omitted by the request projection limit."),
            ]
        projected = await context.video_session.project_video(
            content_identity=f"{record['content_sha256']}:{record['size_bytes']}",
            source_path=snapshot.temp_path,
            allocation=video_allocation,
            request_context=context.request_context,
        )
        return [text_part, *projected.copy_parts(), *_video_note(projected.reason)]
    except (ExternalServiceError, InsufficientDiskSpaceError) as exception:
        return _unavailable_part(attachment, reason=project_public_error(exception).message)
    except TimeoutError:
        return _unavailable_part(
            attachment,
            reason="File verification is temporarily unavailable. Retry this attachment read.",
        )
    except FileStorageSecurityError:
        return _unavailable_part(attachment, reason="Attachment file is unavailable.")
    finally:
        close_attachment_descriptor_snapshot(snapshot)
