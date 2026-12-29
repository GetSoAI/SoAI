"""SoAI - SoAI path link message finalization [backend/features/api/runtime/soai_links/message_finalization.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from functools import partial
from typing import TYPE_CHECKING

from core.concurrency.deadlines import deadline_after
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.timing.constants import INTERACTIVE_TIMEOUT_SEC
from core.workspaces.soai_path_link_codec import (
    extract_soai_path_tokens,
    strip_soai_path_tokens,
)
from features.api.runtime.conversation_workspace_scope import (
    build_conversation_workspace_scope,
)
from features.api.runtime.soai_links.content_parts import (
    base_parts_with_single_text,
    content_has_soai_path_tokens,
    message_content_parts,
    message_copy,
    raw_text_part,
)
from features.api.runtime.soai_links.resolution import resolve_soai_path_token

if TYPE_CHECKING:
    from core.concurrency.deadlines import MonotonicDeadline
    from core.types.json import JSONDict
    from features.api.runtime.context import ApiContext
    from features.api.runtime.conversation_workspace_scope import (
        ConversationWorkspaceScope,
    )
    from features.api.runtime.user_types import CurrentUser

__all__ = ("finalize_soai_links_in_messages",)


def _finalize_user_message(
    *,
    message: JSONDict,
    scope: ConversationWorkspaceScope,
    deadline: MonotonicDeadline,
) -> JSONDict:
    content = message.get("content")
    parts = message_content_parts(content)
    raw_text = raw_text_part(parts)
    if raw_text is None:
        return message
    tokens = extract_soai_path_tokens(raw_text)
    if not tokens:
        return message
    base_parts = base_parts_with_single_text(parts, strip_soai_path_tokens(raw_text))
    resolved_parts: list[JSONDict] = []
    resolved_by_path: dict[str, JSONDict] = {}
    for token in tokens:
        resolved = resolved_by_path.get(token.virtual_path)
        if resolved is None:
            resolved = resolve_soai_path_token(scope=scope, token=token, deadline=deadline)
            resolved_by_path[token.virtual_path] = resolved
        resolved_parts.append(dict(resolved))
    message["content"] = [*base_parts, *resolved_parts]
    return message


async def finalize_soai_links_in_messages(
    *,
    messages: list[JSONDict],
    current_user: CurrentUser,
    conversation_record: JSONDict,
    api_context: ApiContext,
) -> list[JSONDict]:
    finalized: list[JSONDict] = []
    scope: ConversationWorkspaceScope | None = None
    deadline = deadline_after(float(INTERACTIVE_TIMEOUT_SEC))
    for message in messages:
        next_message = message_copy(message)
        if next_message.get("role") != "user":
            finalized.append(next_message)
            continue
        requires_scope = content_has_soai_path_tokens(next_message.get("content"))
        if not requires_scope:
            finalized.append(next_message)
            continue
        if scope is None:
            scope = await run_joined_thread_call(
                partial(
                    build_conversation_workspace_scope,
                    current_user=current_user,
                    conversation_record=conversation_record,
                    api_context=api_context,
                ),
                task_name="webui-soai-link-message-workspace",
                pool=api_context.dependencies.file_content_pool,
                admission_deadline=deadline,
                retain_resources_until_complete=True,
            )
        finalized.append(
            await run_joined_thread_call(
                partial(
                    _finalize_user_message, message=next_message, scope=scope, deadline=deadline
                ),
                task_name="webui-soai-link-message-targets",
                pool=api_context.dependencies.file_content_pool,
                admission_deadline=deadline,
                retain_resources_until_complete=True,
            )
        )
    return finalized
