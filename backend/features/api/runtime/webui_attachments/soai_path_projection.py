"""SoAI - Provider projection for WebUI SoAI path attachments [backend/features/api/runtime/webui_attachments/soai_path_projection.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from functools import partial
from typing import TYPE_CHECKING

from core.concurrency.deadlines import deadline_after
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.errors.exceptions import NotFoundError, SecurityError, ValidationError
from core.timing.constants import INTERACTIVE_TIMEOUT_SEC
from core.workspaces.soai_path_content_validation import validate_soai_path_content_part
from core.workspaces.soai_path_part_fields import (
    source_reference_value,
    workspace_fingerprint,
)
from features.api.runtime.webui_attachments.soai_path_file_projection import (
    project_soai_path_file_for_provider,
)
from features.api.runtime.webui_attachments.soai_path_provider_text import (
    build_soai_path_folder_text,
    build_soai_path_reference_text,
    build_soai_path_unavailable_text,
    resolve_optional_soai_path_title,
)
from features.api.runtime.webui_attachments.soai_path_snapshot import (
    load_verified_soai_path_folder_entries,
)
from features.api.runtime.webui_attachments.soai_path_tool_access import resolve_soai_path_reader
from features.api.runtime.webui_attachments.soai_path_workspace_resolution import (
    resolve_matching_soai_path_workspace,
    soai_path_tool_workspace_matches,
)

if TYPE_CHECKING:
    from core.types.json import JSONDict
    from features.api.runtime.webui_attachments.projection_context import (
        WebuiAttachmentProjectionContext,
    )
    from features.api.runtime.webui_attachments.provider_video_budget import ProviderVideoAllocation

__all__ = ("project_soai_path_for_provider",)


async def project_soai_path_for_provider(
    context: WebuiAttachmentProjectionContext,
    *,
    part: JSONDict,
    video_allocation: ProviderVideoAllocation | None = None,
) -> list[JSONDict]:
    try:
        stored_part = validate_soai_path_content_part(dict(part))
        effective_root = await resolve_matching_soai_path_workspace(
            context, stored_fingerprint=workspace_fingerprint(stored_part)
        )
        if effective_root is None:
            return _unavailable(stored_part, "Live target unavailable.")
        deadline = deadline_after(float(INTERACTIVE_TIMEOUT_SEC))
        try:
            if stored_part.get("entry_type") == "file":
                return await project_soai_path_file_for_provider(
                    context,
                    canonical=stored_part,
                    effective_root=effective_root,
                    verification_deadline=deadline,
                    video_allocation=video_allocation,
                )
            entries = await run_joined_thread_call(
                partial(
                    load_verified_soai_path_folder_entries,
                    effective_root=effective_root,
                    canonical=stored_part,
                    deadline=deadline,
                ),
                pool=context.dependencies.file_content_pool,
                admission_deadline=deadline,
                task_name="webui-soai-path-provider-folder",
                retain_resources_until_complete=True,
            )
            if entries is None:
                return _unavailable(stored_part, "Live target changed since attachment.")
            title = source_reference_value(stored_part).rstrip("/").rsplit("/", 1)[-1]
            canonical = {**stored_part, "title": title}
            tool_access = context.soai_path_tool_access
            if (
                tool_access is not None
                and (reader := resolve_soai_path_reader(tool_access, canonical)) is not None
                and soai_path_tool_workspace_matches(context, effective_root=effective_root)
            ):
                return [
                    {
                        "type": "text",
                        "text": build_soai_path_reference_text(canonical, reader=reader),
                    }
                ]
            return [
                {"type": "text", "text": build_soai_path_folder_text(context, canonical, entries)}
            ]
        except TimeoutError:
            return _unavailable(
                stored_part,
                "File verification is temporarily unavailable. Retry this attachment read.",
            )
    except TimeoutError:
        raise
    except (NotFoundError, OSError, SecurityError, ValidationError):
        return _unavailable(part, "Live target unavailable.")


def _unavailable(part: JSONDict, note: str) -> list[JSONDict]:
    return [
        {
            "type": "text",
            "text": build_soai_path_unavailable_text(
                title=resolve_optional_soai_path_title(part), note=note
            ),
        }
    ]
