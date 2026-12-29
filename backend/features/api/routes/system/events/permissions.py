"""SoAI - System event visibility and access permissions [backend/features/api/routes/system/events/permissions.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING

from core.errors.exceptions import StateError
from core.events.types_base import Event
from core.events.types_chat_libraries import (
    ChatPresetLibraryChangedEvent,
    MemoryLibraryChangedEvent,
    PeopleChatChangedEvent,
    StudioPresetLibraryChangedEvent,
)
from core.events.types_conversation import ChatStreamTokenRateEvent
from core.events.types_conversation_durable import (
    ConversationAttentionChangedEvent,
    ConversationInputTerminalEvent,
)
from core.events.types_file_explorer import FileSystemChangedEvent
from core.events.types_mcp import KnowledgePromptStateChangedEvent, MCPNotificationEvent
from core.events.types_skills import ConversationSkillsChangedEvent, SkillLibraryChangedEvent
from core.events.types_system import (
    ChatStreamActivityChangedEvent,
    ChatStreamEvent,
    ChatStreamStatusPreviewEvent,
    ConversationAttachmentChangedEvent,
    ConversationCreatedEvent,
    ConversationDeletedEvent,
    ConversationDraftChangedEvent,
    ConversationInputsChangedEvent,
    ConversationUpdatedEvent,
    KnowledgeAttachmentChangedEvent,
    MessageSavedEvent,
    ModelTestStreamEvent,
    SoAIBenchRunUpdatedEvent,
    ThinkingTailCompletedEvent,
    ToolCallCompletedEvent,
    ToolCallCreatedEvent,
    ToolCallLiveUpdatedEvent,
    ToolCallOutputDeltaEvent,
    ToolCallStartedEvent,
)
from core.events.types_tasks import (
    StudioCreationsChangedEvent,
    TaskCompleteEvent,
    TaskCreatedEvent,
    TaskProgressEvent,
    TaskStatusChangedEvent,
)
from core.events.types_webui import (
    AutomationCreatedEvent,
    AutomationDeletedEvent,
    AutomationRunCreatedEvent,
    AutomationRunUpdatedEvent,
    AutomationUpdatedEvent,
    NotificationCreatedEvent,
    NotificationDeletedEvent,
    NotificationsClearedEvent,
    NotificationsMarkedReadEvent,
    PromptListUpdatedEvent,
    UserPasswordChangedEvent,
    UserSessionInvalidatedEvent,
    UserUsernameChangedEvent,
    UserWorkspaceChangedEvent,
)
from core.mcp.protocols_main import MCPServerProtocol
from core.users.user_id import coerce_optional_user_id
from features.api.routes.system.events.agent_event_types import (
    is_user_scoped_agent_event,
)
from features.api.routes.system.events.file_event_visibility import (
    file_system_event_visible_to_user,
)

if TYPE_CHECKING:
    from core.files.protocols import FilesPathResolverProtocol
    from core.types.json import JSONValue

__all__ = ("event_visible_to_user", "resolve_current_user_id")


def resolve_current_user_id(current_user: Mapping[str, JSONValue]) -> int:
    candidate_user_id = current_user.get("id")
    if isinstance(candidate_user_id, Sequence) and not isinstance(candidate_user_id, str | bytes):
        candidate_user_id = None
    if isinstance(candidate_user_id, bytes):
        candidate_user_id = None
    return coerce_optional_user_id(candidate_user_id) or 0


def event_visible_to_user(
    event: Event,
    *,
    current_user: Mapping[str, JSONValue],
    files: FilesPathResolverProtocol,
    mcp_server: MCPServerProtocol | None,
) -> bool:
    user_id = resolve_current_user_id(current_user)
    if isinstance(
        event,
        PeopleChatChangedEvent
        | MemoryLibraryChangedEvent
        | ChatPresetLibraryChangedEvent
        | StudioPresetLibraryChangedEvent
        | StudioCreationsChangedEvent
        | SkillLibraryChangedEvent
        | ConversationSkillsChangedEvent,
    ):
        return event.user_id == user_id
    if isinstance(event, PromptListUpdatedEvent):
        return event.user_id == user_id
    if isinstance(event, ConversationAttentionChangedEvent):
        return event.user_id == user_id
    if isinstance(
        event,
        UserPasswordChangedEvent
        | UserUsernameChangedEvent
        | UserSessionInvalidatedEvent
        | UserWorkspaceChangedEvent,
    ):
        return event.user_id == user_id
    if isinstance(
        event,
        NotificationCreatedEvent
        | NotificationDeletedEvent
        | NotificationsClearedEvent
        | NotificationsMarkedReadEvent,
    ):
        return event.user_id == user_id
    if isinstance(
        event,
        AutomationCreatedEvent
        | AutomationUpdatedEvent
        | AutomationDeletedEvent
        | AutomationRunCreatedEvent
        | AutomationRunUpdatedEvent,
    ):
        return event.user_id == user_id
    if isinstance(
        event,
        ConversationCreatedEvent
        | ConversationUpdatedEvent
        | ConversationDeletedEvent
        | ConversationDraftChangedEvent
        | ConversationAttachmentChangedEvent
        | KnowledgeAttachmentChangedEvent
        | MessageSavedEvent
        | ConversationInputsChangedEvent
        | ConversationInputTerminalEvent,
    ):
        return event.user_id == user_id
    if isinstance(
        event,
        ToolCallCreatedEvent
        | ToolCallStartedEvent
        | ToolCallCompletedEvent
        | ToolCallLiveUpdatedEvent
        | ToolCallOutputDeltaEvent
        | ThinkingTailCompletedEvent,
    ):
        return event.user_id == user_id
    if isinstance(event, ChatStreamEvent | ChatStreamActivityChangedEvent):
        return event.user_id == user_id
    if isinstance(event, ChatStreamStatusPreviewEvent | ChatStreamTokenRateEvent):
        return event.user_id == user_id
    if isinstance(event, KnowledgePromptStateChangedEvent):
        return event.user_id == user_id
    if isinstance(event, ModelTestStreamEvent):
        return event.user_id == user_id
    if isinstance(event, SoAIBenchRunUpdatedEvent):
        return event.user_id == user_id
    if isinstance(event, FileSystemChangedEvent):
        return file_system_event_visible_to_user(
            event,
            current_user=current_user,
            files=files,
        )
    if is_user_scoped_agent_event(event):
        return event.user_id == user_id
    if isinstance(
        event,
        TaskCreatedEvent | TaskStatusChangedEvent | TaskProgressEvent | TaskCompleteEvent,
    ):
        try:
            event_user_id = event.user_id
        except AttributeError:
            event_user_id = None
        if event_user_id is None:
            return False
        normalized_event_user = coerce_optional_user_id(event_user_id)
        if normalized_event_user is None:
            return False
        if normalized_event_user == user_id:
            return True
        if normalized_event_user == 0 and current_user.get("is_admin") is True:
            return True
        return False
    if isinstance(event, MCPNotificationEvent):
        if mcp_server is None:
            raise StateError("MCP server is not available.")
        try:
            client_id = event.client_id
        except AttributeError:
            client_id = None
        if not client_id:
            return False
        session_user_id = mcp_server.session.get_session_user_id(client_id)
        return session_user_id == user_id
    return True
