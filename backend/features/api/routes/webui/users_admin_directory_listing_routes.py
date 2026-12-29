"""SoAI - Admin host directory listing session routes [backend/features/api/routes/webui/users_admin_directory_listing_routes.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

from fastapi import Depends, Path, Query, Request
from fastapi.responses import JSONResponse

from core.files.host_filesystem_roots import resolve_host_filesystem_root
from core.files.protocols import FileExplorerListingProtocol
from core.logging.trace import get_logger
from core.state.access import AccessAction
from features.api.routes.file_explorer.listing_serialization import (
    serialize_directory_listing_page,
)
from features.api.routes.file_explorer.route_exception_handling import (
    FILE_EXPLORER_ROUTE_EXCEPTIONS,
    handle_file_explorer_route_exception,
)
from features.api.routes.file_explorer.route_execution import (
    execute_file_explorer_route_json,
)
from features.api.runtime.access_dependencies import require_action_dependencies
from features.api.runtime.audit import log_audit_event
from features.api.runtime.container.api_routers import ApiRouters
from features.api.runtime.context import ApiContext, resolve_api_context
from features.api.runtime.current_user import CurrentUser, get_current_user
from features.api.runtime.errors import raise_server_error
from features.api.runtime.responses import create_task_accepted_response
from features.api.schemas.directory_listings import LISTING_ID_PATTERN
from features.api.schemas.users import AdminWorkspaceBrowserListingStart
from features.file_explorer.workspace_scope import FileSystemRootScope

if TYPE_CHECKING:
    from core.types.json import JSONDict

__all__ = ("register_routes",)

LOGGER_NAME = "SoAI.features.api.users_admin_directory_listing_routes"


def _host_root_scope(root_path: str, api_context: ApiContext) -> FileSystemRootScope:
    return FileSystemRootScope(
        root_path=resolve_host_filesystem_root(root_path),
        allow_symlinks=True,
        protected_paths=api_context.dependencies.private_storage.protected_paths,
    )


def _require_listings(request: Request, api_context: ApiContext) -> FileExplorerListingProtocol:
    listings = api_context.dependencies.file_explorer_listings
    if listings is None:
        raise_server_error(request, "File explorer listing service is not available.")
    return listings


def register_routes(routers: ApiRouters) -> None:
    dependencies = require_action_dependencies(AccessAction.USER_ADMIN)

    @routers.webui.post("/users/workspace-browser/listings", dependencies=dependencies)
    async def start_host_listing(
        request: Request,
        body: AdminWorkspaceBrowserListingStart,
        current_user: CurrentUser = Depends(get_current_user),
        api_context: ApiContext = Depends(resolve_api_context),
    ) -> JSONResponse:
        log_audit_event(
            request,
            "LIST_WORKSPACE_BROWSER",
            "file_explorer",
            {"path": body.path, "root_path": body.root_path},
        )
        listings = _require_listings(request, api_context)
        try:
            admission = await listings.start_listing(
                listing_id=body.listing_id,
                user_id=current_user["id"],
                root_scope=_host_root_scope(body.root_path, api_context),
                virtual_path=body.path,
                authority_domain="admin_host",
            )
        except FILE_EXPLORER_ROUTE_EXCEPTIONS as exception:
            await handle_file_explorer_route_exception(
                request,
                exception=exception,
                logger=get_logger(LOGGER_NAME),
                coerce_operation="webui.users.file_browser.listing.start",
                operation="webui.users.file_browser.listing.start",
                log_message="Failed to start host directory listing.",
                server_error_message="Failed to start directory listing.",
            )
        return create_task_accepted_response(
            task_id=admission.task_id,
            commit_deadline_ts_ms=None,
            extra={"listing_id": admission.listing_id, "path": admission.path},
        )

    @routers.webui.get("/users/workspace-browser/listings/{listing_id}", dependencies=dependencies)
    async def get_host_listing_page(
        request: Request,
        listing_id: str = Path(pattern=LISTING_ID_PATTERN),
        root_path: str = Query(min_length=1, description="Native filesystem root"),
        offset: int = Query(default=0, ge=0),
        limit: int = Query(default=400, ge=1, le=1000),
        sort_column: Literal["modified", "name", "size", "type"] = Query(default="name"),
        sort_direction: Literal["asc", "desc"] = Query(default="asc"),
        entry_type: Literal["all", "directory", "file"] = Query(default="all"),
        current_user: CurrentUser = Depends(get_current_user),
        api_context: ApiContext = Depends(resolve_api_context),
    ) -> JSONResponse:
        listings = _require_listings(request, api_context)

        async def run() -> JSONDict:
            root_scope = _host_root_scope(root_path, api_context)
            page = await listings.get_page(
                listing_id=listing_id,
                user_id=current_user["id"],
                root_scope=root_scope,
                offset=offset,
                limit=limit,
                sort_column=sort_column,
                sort_direction=sort_direction,
                entry_type=entry_type,
                authority_domain="admin_host",
            )
            return serialize_directory_listing_page(page, root_path=root_scope.root_path)

        return await execute_file_explorer_route_json(
            request=request,
            run=run,
            logger=get_logger(LOGGER_NAME),
            recoverable_coerce_operation="webui.users.file_browser.listing.page",
            operation="webui.users.file_browser.listing.page",
            recoverable_log_message="Failed to read host directory listing page.",
            server_error_message="Failed to read directory listing.",
        )

    @routers.webui.get(
        "/users/workspace-browser/listings/{listing_id}/locate",
        dependencies=dependencies,
    )
    async def locate_host_listing_entry(
        request: Request,
        listing_id: str = Path(pattern=LISTING_ID_PATTERN),
        root_path: str = Query(min_length=1, description="Native filesystem root"),
        name: str = Query(min_length=1),
        sort_column: Literal["modified", "name", "size", "type"] = Query(default="name"),
        sort_direction: Literal["asc", "desc"] = Query(default="asc"),
        entry_type: Literal["all", "directory", "file"] = Query(default="all"),
        current_user: CurrentUser = Depends(get_current_user),
        api_context: ApiContext = Depends(resolve_api_context),
    ) -> JSONResponse:
        listings = _require_listings(request, api_context)

        async def run() -> JSONDict:
            result = await listings.locate(
                listing_id=listing_id,
                user_id=current_user["id"],
                root_scope=_host_root_scope(root_path, api_context),
                name=name,
                sort_column=sort_column,
                sort_direction=sort_direction,
                entry_type=entry_type,
                authority_domain="admin_host",
            )
            return {"offset": result.offset}

        return await execute_file_explorer_route_json(
            request=request,
            run=run,
            logger=get_logger(LOGGER_NAME),
            recoverable_coerce_operation="webui.users.file_browser.listing.locate",
            operation="webui.users.file_browser.listing.locate",
            recoverable_log_message="Failed to locate host directory listing entry.",
            server_error_message="Failed to locate directory entry.",
        )

    @routers.webui.delete(
        "/users/workspace-browser/listings/{listing_id}",
        dependencies=dependencies,
    )
    async def release_host_listing(
        request: Request,
        listing_id: str = Path(pattern=LISTING_ID_PATTERN),
        current_user: CurrentUser = Depends(get_current_user),
        api_context: ApiContext = Depends(resolve_api_context),
    ) -> JSONResponse:
        listings = _require_listings(request, api_context)

        async def run() -> JSONDict:
            await listings.release(
                listing_id=listing_id,
                user_id=current_user["id"],
                authority_domain="admin_host",
            )
            return {"status": "released", "listing_id": listing_id}

        return await execute_file_explorer_route_json(
            request=request,
            run=run,
            logger=get_logger(LOGGER_NAME),
            recoverable_coerce_operation="webui.users.file_browser.listing.release",
            operation="webui.users.file_browser.listing.release",
            recoverable_log_message="Failed to release host directory listing.",
            server_error_message="Failed to release directory listing.",
        )
