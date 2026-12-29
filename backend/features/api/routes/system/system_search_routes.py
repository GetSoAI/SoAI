"""SoAI - Global search routes [backend/features/api/routes/system/system_search_routes.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated

from fastapi import Depends, Query, Request

from core.conversations.conversation_identifier import parse_conversation_identifier
from core.errors.exception_logging import log_exception
from core.errors.public_projection import project_public_error
from core.errors.recoverable_exceptions import RECOVERABLE_EXCEPTIONS
from core.logging.trace import get_logger
from core.state.access import AccessAction
from core.state.errors import (
    DatabaseReadCleanupError,
    DatabaseTimeoutError,
    DatabaseUnavailableError,
)
from core.studio.account_access import STUDIO_READ_ACTIONS
from features.api.middleware.acl_enforcement import resolve_request_effective_actions
from features.api.runtime.access_dependencies import require_action_dependencies
from features.api.runtime.container.api_routers import ApiRouters
from features.api.runtime.context import ApiContext, resolve_api_context
from features.api.runtime.current_user import CurrentUser, get_current_user
from features.api.runtime.errors import raise_server_error
from features.api.runtime.request_disconnect import run_with_request_disconnect_watch
from features.api.schemas.search import SearchResults

if TYPE_CHECKING:
    from core.types.json import JSONDict

__all__ = ("register_routes",)

LOGGER_NAME = "SoAI.features.api.system_search_routes"
OPERATION = "api_system.global_search"


def register_routes(routers: ApiRouters) -> None:
    @routers.search.get(
        "/search",
        response_model=SearchResults,
        dependencies=require_action_dependencies(AccessAction.SEARCH_READ),
    )
    async def global_search(
        request: Request,
        query: str = Query(..., min_length=2, max_length=50, alias="q"),
        limit: int = Query(5, ge=1, le=20),
        current_user: CurrentUser = Depends(get_current_user),
        api_context: ApiContext = Depends(resolve_api_context),
        include_studio: Annotated[bool, Query()] = True,
        studio_only: Annotated[bool, Query()] = False,
    ) -> SearchResults:
        if not query.strip():
            return SearchResults()
        try:
            actions = await resolve_request_effective_actions(request)
            conversation_identifier = parse_conversation_identifier(query)
            if conversation_identifier is not None:
                if studio_only or AccessAction.AUTH_COOKIE not in actions:
                    return SearchResults()
                conversation_records = api_context.dependencies.database_conversations
                referenced_conversations = (
                    await conversation_records.search_conversation_by_identifier(
                        current_user["id"],
                        conversation_identifier,
                    )
                )
                return SearchResults.model_validate(
                    {"conversations": referenced_conversations},
                )
            results = (
                {}
                if studio_only
                else await _search_catalog(api_context, actions, current_user, query, limit)
            )
            studio_search_error = None
            if (
                include_studio
                and len(query.strip()) >= 2
                and (STUDIO_READ_ACTIONS | {AccessAction.AUTH_COOKIE}).issubset(actions)
            ):
                try:
                    results["studio_tasks"] = await run_with_request_disconnect_watch(
                        request,
                        lambda _disconnect: api_context.dependencies.database_studio_catalog.search_owned_studio(
                            current_user["id"], query, limit
                        ),
                        cancel_operation_on_disconnect=True,
                    )
                except (
                    DatabaseReadCleanupError,
                    DatabaseTimeoutError,
                    DatabaseUnavailableError,
                ) as exception:
                    if isinstance(exception, DatabaseReadCleanupError):
                        log_exception(
                            get_logger(LOGGER_NAME),
                            exception,
                            message="Studio search read connection cleanup failed",
                            operation=OPERATION,
                            trace_id=request.state.context.trace_id,
                            level="warning",
                        )
                    studio_search_error = str(project_public_error(exception).code)
            return SearchResults.model_validate(
                {**results, "studio_search_error": studio_search_error}
            )
        except RECOVERABLE_EXCEPTIONS as exception:
            log_exception(
                get_logger(LOGGER_NAME),
                exception,
                message="Global search failed",
                operation=OPERATION,
                trace_id=request.state.context.trace_id,
            )
            raise_server_error(request, "An error occurred during search.")


async def _search_catalog(
    context: ApiContext,
    actions: frozenset[AccessAction],
    user: CurrentUser,
    query: str,
    limit: int,
) -> dict[str, list[JSONDict]]:
    dependencies = context.dependencies
    plugin_data = (
        await dependencies.plugin_manager.list_plugins()
        if AccessAction.PLUGIN_READ in actions
        else None
    )
    model_data = (
        await dependencies.model_information_service.model_get_formatted_list()
        if AccessAction.MODEL_READ in actions
        else None
    )
    hardware_data = (
        await dependencies.hw_manager.get_system_info(
            cache=True,
            include_gpu_capabilities=False,
            components=("cpus", "gpu", "disk", "network"),
        )
        if AccessAction.HARDWARE_READ in actions
        else None
    )
    results: dict[str, list[JSONDict]] = {}
    if plugin_data is not None or model_data is not None or hardware_data is not None:
        results.update(
            dependencies.state_aggregator.search_store.search_with_data(
                query, plugin_data, model_data, hardware_data, limit
            )
        )
    if AccessAction.AUTH_COOKIE in actions:
        results["conversations"] = (
            await dependencies.database_conversations.search_conversation_titles(
                user["id"], query, limit
            )
        )
        results["prompts"] = await dependencies.database_prompts.search_prompt_titles(
            user["id"], query, limit
        )
    return results
