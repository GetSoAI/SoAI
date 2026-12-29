"""SoAI - SoAI path finalization for input queue prompts [backend/features/api/runtime/soai_links/input_queue_finalization.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from functools import partial
from typing import TYPE_CHECKING

from core.concurrency.deadlines import deadline_after
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.errors.exceptions import ValidationError
from core.files.content_errors import FileContentChangedError
from core.timing.constants import INTERACTIVE_TIMEOUT_SEC
from core.workspaces.soai_path_content_validation import validate_soai_path_content_part
from core.workspaces.soai_path_part_fields import (
    source_reference_value,
    target_fingerprint_value,
    tool_reference_value,
    workspace_fingerprint,
)
from core.workspaces.soai_path_resolution import build_soai_path_content_part
from features.api.runtime.conversation_workspace_scope import (
    build_conversation_workspace_scope,
)
from features.api.runtime.soai_links.content_parts import (
    message_content_from_text_and_attachments,
    split_finalized_message_content,
)
from features.api.runtime.soai_links.message_finalization import (
    finalize_soai_links_in_messages,
)

if TYPE_CHECKING:
    from core.concurrency.deadlines import MonotonicDeadline
    from core.types.json import JSONDict, JSONValue
    from features.api.runtime.context import ApiContext
    from features.api.runtime.conversation_workspace_scope import (
        ConversationWorkspaceScope,
    )
    from features.api.runtime.user_types import CurrentUser

__all__ = ("finalize_input_queue_soai_links",)


def _contains_soai_path_part(content: JSONValue) -> bool:
    if not isinstance(content, list):
        return False
    for part in content:
        if isinstance(part, dict) and part.get("type") == "soai_path":
            return True
    return False


def _canonicalize_soai_path_parts(
    *,
    content: list[JSONValue],
    scope: ConversationWorkspaceScope,
    deadline: MonotonicDeadline,
) -> list[JSONValue]:
    canonical_content: list[JSONValue] = []
    for part in content:
        if not isinstance(part, dict) or part.get("type") != "soai_path":
            canonical_content.append(part)
            continue
        validated = validate_soai_path_content_part(dict(part))
        if workspace_fingerprint(validated) != scope.root_fingerprint:
            raise ValidationError("SoAI path workspace scope is stale.")
        canonical_part = build_soai_path_content_part(
            effective_workspace_root=scope.effective_root_real,
            root_fingerprint=scope.root_fingerprint,
            conversation_virtual_path=source_reference_value(validated),
            deadline=deadline,
        )
        if validated.get("entry_type") != canonical_part.get("entry_type"):
            raise FileContentChangedError("SoAI path target type changed before enqueue.")
        if target_fingerprint_value(validated) != target_fingerprint_value(canonical_part):
            raise FileContentChangedError("SoAI path target changed before enqueue.")
        if tool_reference_value(validated) != tool_reference_value(canonical_part):
            raise FileContentChangedError("SoAI path tool reference changed before enqueue.")
        canonical_content.append(canonical_part)
    return canonical_content


def _canonicalize_queued_attachments(
    *,
    attachment_content: list[JSONValue],
    current_user: CurrentUser,
    conversation_record: JSONDict,
    api_context: ApiContext,
    deadline: MonotonicDeadline,
) -> list[JSONValue]:
    scope = build_conversation_workspace_scope(
        current_user=current_user,
        conversation_record=conversation_record,
        api_context=api_context,
    )
    return _canonicalize_soai_path_parts(content=attachment_content, scope=scope, deadline=deadline)


async def finalize_input_queue_soai_links(
    *,
    text: str | None,
    attachment_content: list[JSONValue],
    current_user: CurrentUser,
    conversation_record: JSONDict,
    api_context: ApiContext,
) -> tuple[str | None, list[JSONValue]]:
    if _contains_soai_path_part(attachment_content):
        deadline = deadline_after(float(INTERACTIVE_TIMEOUT_SEC))
        attachment_content = await run_joined_thread_call(
            partial(
                _canonicalize_queued_attachments,
                attachment_content=attachment_content,
                current_user=current_user,
                conversation_record=conversation_record,
                api_context=api_context,
                deadline=deadline,
            ),
            task_name="webui-soai-link-queue-targets",
            pool=api_context.dependencies.file_content_pool,
            admission_deadline=deadline,
            retain_resources_until_complete=True,
        )
    finalized_messages = await finalize_soai_links_in_messages(
        messages=[
            {
                "role": "user",
                "content": message_content_from_text_and_attachments(text, attachment_content),
            },
        ],
        current_user=current_user,
        conversation_record=conversation_record,
        api_context=api_context,
    )
    if len(finalized_messages) != 1:
        raise ValidationError("Input queue finalization produced an invalid message count.")
    return split_finalized_message_content(finalized_messages[0].get("content"))
