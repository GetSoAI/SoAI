"""SoAI - SoAI path operation conversation scope [backend/features/api/routes/webui/soai_path_operation_scope.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from functools import partial
from typing import TYPE_CHECKING

from fastapi import Request

from core.concurrency.deadlines import deadline_after
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.timing.constants import LOCAL_IO_TIMEOUT_SEC
from features.api.runtime.context import ApiContext
from features.api.runtime.conversation_access import require_conversation_access
from features.api.runtime.conversation_workspace_scope import (
    ConversationWorkspaceScope,
    build_conversation_workspace_scope,
)
from features.api.runtime.current_user import CurrentUser

if TYPE_CHECKING:
    from core.concurrency.deadlines import MonotonicDeadline

__all__ = ("conversation_soai_path_scope",)


async def conversation_soai_path_scope(
    *,
    request: Request,
    conv_id: str,
    current_user: CurrentUser,
    api_context: ApiContext,
    deadline: MonotonicDeadline | None = None,
) -> ConversationWorkspaceScope:
    conversation_record = await require_conversation_access(
        request,
        api_context=api_context,
        conv_id=conv_id,
        user_id=current_user["id"],
    )
    return await run_joined_thread_call(
        partial(
            build_conversation_workspace_scope,
            current_user=current_user,
            conversation_record=conversation_record,
            api_context=api_context,
        ),
        task_name="webui-soai-path-workspace",
        pool=api_context.dependencies.file_content_pool,
        admission_deadline=deadline or deadline_after(LOCAL_IO_TIMEOUT_SEC),
        retain_resources_until_complete=True,
    )
