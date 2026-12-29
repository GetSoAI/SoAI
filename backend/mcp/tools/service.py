"""SoAI - MCP utility tools service [backend/mcp/tools/service.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Mapping
from typing import TYPE_CHECKING

from core.agent.protocols import AgentSubagentServiceProtocol
from core.concurrency.bounded_blocking import shutdown_bounded_pool_executor
from core.errors.exception_logging import log_handled_exception
from core.errors.exceptions import (
    ConfigurationError,
    SecurityError,
    ServiceUnavailableError,
    SoAIError,
    SoAITimeoutError,
    StateError,
    ValidationError,
)
from core.errors.payload import ErrorPublicPayload
from core.errors.public_projection import project_public_error
from core.logging.trace import get_logger
from core.math.symbolic_process import SymbolicMathRunner
from core.mcp.image_tool_schema import project_local_image_tool_definition
from core.mcp.protocols_main import ShellBackgroundServiceProtocol
from core.media.image_outcome_fields import decode_image_failure, encode_image_failure
from core.studio.account_access import STUDIO_READ_ACTIONS
from core.studio.image_tool_capability import StudioImageToolCapability
from core.studio.tool_intent import StudioToolIntentFailure, tool_arguments_fingerprint
from core.studio.tool_operations import LOCAL_IMAGE_TOOL_NAMES
from core.studio.tool_services import StudioToolServices
from core.timing.constants import CONTROL_TIMEOUT_SEC
from mcp.tools.access_control import user_has_tool_action
from mcp.tools.error import MCPToolError
from mcp.tools.generate_image_config import resolve_generate_image_engine
from mcp.tools.generate_image_horde_rate_limit import AnonymousHordeRateGate
from mcp.tools.generate_image_soai_intent import (
    prepare_soai_image_intent,
    project_image_tool_failure_param,
)
from mcp.tools.grep_ripgrep_binary import RipgrepBinaryResolver
from mcp.tools.handlers import build_internal_utility_tool_handlers
from mcp.tools.internal_protocols import MCPUtilityToolsDependencies
from mcp.tools.news_cache import NewsResponseCache
from mcp.tools.news_gal_feed import NewsArticleListSearch
from mcp.tools.news_provider_control import NewsProviderAccessController

if TYPE_CHECKING:
    from core.files.protocols import FileConversionToolProtocol
    from core.state.access import AccessAction
    from core.studio.tool_intent import StudioConversationLineage
    from core.types.json import JSONDict, JSONValue

__all__ = (
    "MCPUtilityTools",
    "MCPUtilityToolsDependencies",
)

LOGGER_NAME = "SoAI.mcp.tools.service"
OPERATION_PROJECT_IMAGE_TOOLS = "mcp.tools.project_image_tool_definitions"


class MCPUtilityTools:
    def __init__(self, deps: MCPUtilityToolsDependencies) -> None:
        self.studio: StudioToolServices | None = None
        self.file_conversion: FileConversionToolProtocol | None = None
        self.protected_paths = deps.protected_paths
        self.database_path = deps.database_path
        self.mutation_locks = deps.mutation_locks
        self.config = deps.config
        self.file_content_pool = deps.file_content_pool
        self.vision_preparation = deps.vision_preparation
        self.ripgrep_binary = RipgrepBinaryResolver(deps.ripgrep_setup_pool_factory)
        self.numeric_math_closed = False
        self.numeric_math_pool = deps.numeric_math_pool
        self.random_generation_pool = deps.random_generation_pool
        self.storage_manager = deps.storage_manager
        self.hardware_manager = deps.hardware_manager
        self.hardware_control = deps.hardware_control
        self.hardware_soaibench = deps.hardware_soaibench
        self.runtime_flags = deps.runtime_flags
        self.http_client = deps.http_client
        self.web_fetcher = deps.web_fetcher
        self.read_audio_gateway = deps.read_audio_gateway
        self.generate_image_horde_rate_gate = AnonymousHordeRateGate()
        self.symbolic_math_runner = SymbolicMathRunner(
            preparation_pool_factory=deps.symbolic_preparation_pool_factory
        )
        self.news_provider_control = NewsProviderAccessController()
        self.news_article_list_search = NewsArticleListSearch()
        self.news_cache = NewsResponseCache()
        self.event_bus = deps.event_bus
        self.active_tool_call_context = deps.active_tool_call_context
        self.active_request_context = deps.active_request_context
        self.files = deps.files
        self.database_files = deps.database_files
        self.database_memory = deps.database_memory
        self.database_plugins = deps.database_plugins
        self.database_users = deps.database_users
        self.database_agent_event_sequences = deps.database_agent_event_sequences
        self.database_agent_todo_state = deps.database_agent_todo_state
        self.database_agent_plan = deps.database_agent_plan
        self.database_conversations = deps.database_conversations
        self.database_messages = deps.database_messages
        self.database_notifications = deps.database_notifications
        self.conversation_attention = deps.conversation_attention
        self.database_password_vault = deps.database_password_vault
        self.database_automations = deps.database_automations
        self.database_chat_identity_defaults = deps.database_chat_identity_defaults
        self.database_chat_model_defaults = deps.database_chat_model_defaults
        self.database_automation_runs = deps.database_automation_runs
        self.database_tool_calls = deps.database_tool_calls
        self.database_read_video = deps.database_read_video
        self.database_skills = deps.database_skills
        self.task_registry = deps.task_registry
        self.task_cancellation_binder = deps.task_cancellation_binder
        self.model_resolution_service = deps.model_resolution_service
        self.model_information_service = deps.model_information_service
        self.model_virtual_model_service = deps.model_virtual_model_service
        self.secret_handle_store = deps.secret_handle_store
        self.messaging_platform_detector = deps.messaging_platform_detector
        self.messaging_parser_registry_factory = deps.messaging_parser_registry_factory
        self.parser_registry_factory = deps.parser_registry_factory
        self.document_reader = deps.document_reader
        self.terminal = deps.terminal
        self.mcp_remote = deps.mcp_remote
        self.runtime_sessions = deps.runtime_sessions
        self.browser_sessions = deps.browser_sessions
        self.prompt_token_counter = deps.prompt_token_counter
        self.subagent_service = deps.subagent_service
        self.shell_background_service = deps.shell_background_service

    def attach_studio(self, services: StudioToolServices) -> None:
        if self.studio is not None:
            raise StateError("Studio tool services are already attached.")
        self.studio = services

    def attach_file_conversion(self, service: FileConversionToolProtocol) -> None:
        if self.file_conversion is not None:
            raise StateError("File conversion is already attached.")
        self.file_conversion = service

    async def prepare_image_tool_intent(
        self,
        arguments: JSONDict,
        tool_name: str = "generate_image",
        lineage: StudioConversationLineage | None = None,
    ) -> JSONDict | None:
        try:
            intent = await prepare_soai_image_intent(
                self.config,
                self.studio.submission if self.studio is not None else None,
                arguments,
                tool_name=tool_name,
                lineage=lineage,
            )
            return intent.to_dict() if intent is not None else None
        except (
            ValidationError,
            MCPToolError,
            ServiceUnavailableError,
            SoAITimeoutError,
            ConfigurationError,
        ) as failure:
            project_image_tool_failure_param(failure, tool_name)
            public = (
                failure.public_error
                if isinstance(failure, MCPToolError) and failure.public_error is not None
                else (
                    ErrorPublicPayload(
                        code=str(failure.code),
                        message=failure.message,
                        http_status=failure.http_status,
                    )
                    if isinstance(failure, MCPToolError)
                    else project_public_error(failure)
                )
            )
            return StudioToolIntentFailure(
                tool_arguments_fingerprint(arguments, tool_name=tool_name),
                decode_image_failure(encode_image_failure(public)),
                (
                    failure.rpc_code
                    if isinstance(failure, MCPToolError)
                    else -32602 if isinstance(failure, ValidationError) else -32603
                ),
            ).to_dict()

    async def user_has_tool_action(
        self,
        *,
        user_id: int,
        action: AccessAction,
        credential_actions: frozenset[AccessAction] | None,
    ) -> bool:
        return await user_has_tool_action(
            self, user_id=user_id, action=action, credential_actions=credential_actions
        )

    async def project_image_tool_definitions(
        self,
        definitions: Mapping[str, JSONDict],
        *,
        user_id: int,
        credential_actions: frozenset[AccessAction] | None,
    ) -> dict[str, JSONDict]:
        selected = {
            name: definition
            for name, definition in definitions.items()
            if name in LOCAL_IMAGE_TOOL_NAMES
        }
        if not selected:
            return {}
        capabilities: tuple[StudioImageToolCapability, ...] | None = ()
        if (
            self.studio is not None
            and user_id > 0
            and (credential_actions is None or STUDIO_READ_ACTIONS <= credential_actions)
        ):
            try:
                async with asyncio.timeout(CONTROL_TIMEOUT_SEC):
                    capabilities = await self.studio.submission.image_tool_capabilities(user_id)
            except SecurityError:
                capabilities = ()
            except (TimeoutError, SoAIError) as exception:
                capabilities = None
                log_handled_exception(
                    get_logger(LOGGER_NAME),
                    exception,
                    message="Local image tool constraints are unavailable for this catalog.",
                    operation=OPERATION_PROJECT_IMAGE_TOOLS,
                    level="warning",
                )
        try:
            local_generation_default = resolve_generate_image_engine(self.config) == "soai"
        except MCPToolError:
            local_generation_default = None
        return {
            name: project_local_image_tool_definition(
                name,
                definition,
                capabilities,
                local_generation_default=local_generation_default,
            )
            for name, definition in selected.items()
        }

    def get_tool_handlers(self) -> dict[str, Callable[[JSONDict], Awaitable[JSONValue]]]:
        return build_internal_utility_tool_handlers(self)

    def attach_subagent_service(self, service: AgentSubagentServiceProtocol) -> None:
        self.subagent_service = service

    def attach_shell_background_service(self, service: ShellBackgroundServiceProtocol) -> None:
        self.shell_background_service = service

    async def shutdown(self) -> None:
        try:
            self.numeric_math_closed = True
            shutdown_bounded_pool_executor(self.random_generation_pool)
            shutdown_bounded_pool_executor(self.numeric_math_pool)
            self.symbolic_math_runner.shutdown()
            if self.shell_background_service is not None:
                await self.shell_background_service.shutdown()
            await self.browser_sessions.shutdown()
        finally:
            await self.ripgrep_binary.shutdown()
