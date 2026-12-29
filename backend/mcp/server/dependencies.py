"""SoAI - MCP server dependency bundle [backend/mcp/server/dependencies.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import contextvars
from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from typing import TYPE_CHECKING

import httpx2

from core.attachments.protocols_database import (
    DatabaseConversationKnowledgeAttachmentsProtocol,
)
from core.browser.playwright_session_resources import PlaywrightSessionResources
from core.calendar.protocols import CalendarServiceProtocol
from core.concurrency.bounded_blocking import BoundedBlockingPool
from core.concurrency.path_tree_lock import AsyncPathTreeLock
from core.config.protocols import ConfigProtocol
from core.conversations.protocols_database_agents import (
    DatabaseAgentEventSequencesProtocol,
    DatabaseAgentPlanProtocol,
    DatabaseAgentTodoStateProtocol,
)
from core.conversations.protocols_database_conversation_records import (
    DatabaseConversationsProtocol,
)
from core.conversations.protocols_database_conversations import DatabaseMessagesProtocol
from core.conversations.protocols_database_password_vault import (
    DatabasePasswordVaultProtocol,
)
from core.database.protocols_tasks import DatabaseTasksProtocol
from core.di.validation import require_dependencies
from core.events.protocols import EventBusProtocol
from core.external_accounts.protocols import (
    ExternalAccountsServiceProtocol,
    LinkedAccountQueryProtocol,
)
from core.files.protocols import (
    DatabaseFilesProtocol,
    DocumentReaderProtocol,
    FileParserProtocol,
)
from core.hardware.protocols import (
    HardwareControlServiceProtocol,
    HardwareManagerProtocol,
)
from core.hardware.protocols_soaibench import SoAIBenchServiceProtocol
from core.hardware.protocols_storage import StorageManagerProtocol
from core.licensing.protocols import LicensingStatusProtocol
from core.mail.protocols import MailServiceProtocol
from core.mcp.protocols_main import MCPRemoteProtocol
from core.mcp.protocols_storage import DatabaseMemoryProtocol
from core.media.vision_preparation_async import VisionPreparationResources
from core.metrics.protocols import MetricsManagerProtocol
from core.notifications.protocols import ConversationAttentionCoordinatorProtocol
from core.notifications.protocols_database import DatabaseNotificationsProtocol
from core.plugins.protocols_database import DatabasePluginsProtocol
from core.prompts.protocols_database import DatabasePromptsProtocol
from core.rag.protocols import DatabaseKnowledgePromptStateProtocol
from core.runtime.protocols import RuntimeFlagsViewProtocol
from core.runtime.request_context import RequestContext
from core.secrets.handle_store import SecretHandleStore
from core.skills.protocols import SkillRepositoryProtocol
from core.tasks.protocols import (
    CancellationEventBusProtocol,
    CancellationHistoryProtocol,
    TaskCancellationBinderProtocol,
    TaskFinalizerTrackerProtocol,
    TaskRegistryProtocol,
    TokenCollectionProtocol,
)
from core.tasks.protocols_query import TaskRegistryQueryView
from core.terminal.protocols import TerminalServiceProtocol
from core.tool_calls.current_tool_call import CurrentToolCallIdentity
from core.users.protocols_database import DatabaseUsersProtocol
from mcp.registry.internal_protocols import MCPConnectionRegistryProtocol
from mcp.server.component_factory import ComponentFactoryInputs, MCPServerComponents
from mcp.shared_persistence_dependencies import MCPSharedPersistence

if TYPE_CHECKING:
    from core.mcp.protocols_main import ReadAudioGatewayProtocol
    from core.models.protocols import (
        ModelInformationServiceProtocol,
        ModelResolutionServiceProtocol,
        VirtualModelServiceProtocol,
    )
    from core.openai.token_counter import PromptTokenCounter
    from core.plugins.protocols import PluginManagerProtocol

__all__ = ("MCPServerDependencies",)


@dataclass(frozen=True, slots=True)
class MCPServerDependencies(MCPSharedPersistence):
    protected_paths: tuple[str, ...]
    file_content_pool: BoundedBlockingPool
    vision_preparation: VisionPreparationResources
    database_path: str
    mutation_locks: AsyncPathTreeLock
    numeric_math_pool: BoundedBlockingPool
    random_generation_pool: BoundedBlockingPool
    ripgrep_setup_pool_factory: Callable[[], BoundedBlockingPool]
    playwright_sessions: PlaywrightSessionResources
    config: ConfigProtocol
    licensing_status: LicensingStatusProtocol
    storage_manager: StorageManagerProtocol
    hardware_manager: HardwareManagerProtocol
    hardware_control: HardwareControlServiceProtocol
    hardware_soaibench: SoAIBenchServiceProtocol
    runtime_flags: RuntimeFlagsViewProtocol
    active_client_context: contextvars.ContextVar[str | None]
    active_task_context: contextvars.ContextVar[str | None]
    active_user_id_context: contextvars.ContextVar[int]
    active_tool_call_context: contextvars.ContextVar[CurrentToolCallIdentity | None]
    active_request_context: contextvars.ContextVar[RequestContext | None]
    database_files: DatabaseFilesProtocol
    database_conversation_knowledge_attachments: DatabaseConversationKnowledgeAttachmentsProtocol
    database_knowledge_prompt_state: DatabaseKnowledgePromptStateProtocol
    database_users: DatabaseUsersProtocol
    database_conversations: DatabaseConversationsProtocol
    database_skills: SkillRepositoryProtocol
    database_messages: DatabaseMessagesProtocol
    database_agent_event_sequences: DatabaseAgentEventSequencesProtocol
    database_agent_todo_state: DatabaseAgentTodoStateProtocol
    database_agent_plan: DatabaseAgentPlanProtocol
    database_prompts: DatabasePromptsProtocol
    database_notifications: DatabaseNotificationsProtocol
    conversation_attention: ConversationAttentionCoordinatorProtocol
    database_password_vault: DatabasePasswordVaultProtocol
    database_plugins: DatabasePluginsProtocol
    database_tasks: DatabaseTasksProtocol
    event_bus: EventBusProtocol
    task_registry: TaskRegistryProtocol
    task_registry_queries: TaskRegistryQueryView
    cancellation_history: CancellationHistoryProtocol
    cancellation_event_bus: CancellationEventBusProtocol
    token_collection: TokenCollectionProtocol
    cancellation_binder: TaskCancellationBinderProtocol
    finalizer_tracker: TaskFinalizerTrackerProtocol
    model_resolution_service: ModelResolutionServiceProtocol
    model_information_service: ModelInformationServiceProtocol
    model_virtual_model_service: VirtualModelServiceProtocol
    plugin_manager: PluginManagerProtocol
    metrics_manager: MetricsManagerProtocol
    connection_registry: MCPConnectionRegistryProtocol
    mcp_remote: MCPRemoteProtocol
    prompt_token_counter: PromptTokenCounter
    external_accounts: ExternalAccountsServiceProtocol
    mail_account_queries: LinkedAccountQueryProtocol
    calendar_account_queries: LinkedAccountQueryProtocol
    mail: MailServiceProtocol
    calendar: CalendarServiceProtocol
    terminal: TerminalServiceProtocol
    database_memory: DatabaseMemoryProtocol | None
    secret_handle_store: SecretHandleStore
    http_client: httpx2.AsyncClient | None
    parser_registry_factory: Callable[[], dict[str, FileParserProtocol]]
    document_reader: DocumentReaderProtocol
    read_audio_gateway: ReadAudioGatewayProtocol
    messaging_platform_detector: Callable[[str], str | None]
    messaging_parser_registry_factory: Callable[[], dict[str, FileParserProtocol]]
    server_components_builder: Callable[
        [ComponentFactoryInputs, Callable[[], Coroutine[None, None, None]]],
        MCPServerComponents,
    ]
    symbolic_preparation_pool_factory: Callable[[], BoundedBlockingPool] | None = None

    def __post_init__(self) -> None:
        require_dependencies(
            owner="MCPServerDependencies",
            protected_paths=self.protected_paths,
            file_content_pool=self.file_content_pool,
            vision_preparation=self.vision_preparation,
            database_path=self.database_path,
            mutation_locks=self.mutation_locks,
            numeric_math_pool=self.numeric_math_pool,
            random_generation_pool=self.random_generation_pool,
            ripgrep_setup_pool_factory=self.ripgrep_setup_pool_factory,
            playwright_sessions=self.playwright_sessions,
            active_client_context=self.active_client_context,
            active_task_context=self.active_task_context,
            active_user_id_context=self.active_user_id_context,
            active_tool_call_context=self.active_tool_call_context,
            active_request_context=self.active_request_context,
            cancellation_binder=self.cancellation_binder,
            cancellation_event_bus=self.cancellation_event_bus,
            cancellation_history=self.cancellation_history,
            config=self.config,
            licensing_status=self.licensing_status,
            connection_registry=self.connection_registry,
            storage_manager=self.storage_manager,
            hardware_manager=self.hardware_manager,
            hardware_control=self.hardware_control,
            hardware_soaibench=self.hardware_soaibench,
            database_agent_event_sequences=self.database_agent_event_sequences,
            database_agent_todo_state=self.database_agent_todo_state,
            database_agent_plan=self.database_agent_plan,
            database_conversations=self.database_conversations,
            database_skills=self.database_skills,
            database_conversation_knowledge_attachments=(
                self.database_conversation_knowledge_attachments
            ),
            database_messages=self.database_messages,
            database_files=self.database_files,
            database_knowledge_prompt_state=self.database_knowledge_prompt_state,
            database_notifications=self.database_notifications,
            conversation_attention=self.conversation_attention,
            database_password_vault=self.database_password_vault,
            database_plugins=self.database_plugins,
            database_prompts=self.database_prompts,
            database_tasks=self.database_tasks,
            database_users=self.database_users,
            event_bus=self.event_bus,
            finalizer_tracker=self.finalizer_tracker,
            mcp_remote=self.mcp_remote,
            prompt_token_counter=self.prompt_token_counter,
            read_audio_gateway=self.read_audio_gateway,
            external_accounts=self.external_accounts,
            mail_account_queries=self.mail_account_queries,
            calendar_account_queries=self.calendar_account_queries,
            mail=self.mail,
            calendar=self.calendar,
            messaging_parser_registry_factory=self.messaging_parser_registry_factory,
            messaging_platform_detector=self.messaging_platform_detector,
            metrics_manager=self.metrics_manager,
            model_information_service=self.model_information_service,
            model_resolution_service=self.model_resolution_service,
            model_virtual_model_service=self.model_virtual_model_service,
            document_reader=self.document_reader,
            parser_registry_factory=self.parser_registry_factory,
            plugin_manager=self.plugin_manager,
            runtime_flags=self.runtime_flags,
            server_components_builder=self.server_components_builder,
            task_registry=self.task_registry,
            task_registry_queries=self.task_registry_queries,
            terminal=self.terminal,
            token_collection=self.token_collection,
            secret_handle_store=self.secret_handle_store,
        )
        self.validate_shared_persistence("MCPServerDependencies")
