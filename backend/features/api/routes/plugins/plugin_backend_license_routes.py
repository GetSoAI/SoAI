"""SoAI - Optional backend license responses [backend/features/api/routes/plugins/plugin_backend_license_routes.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import zipfile

from fastapi import Depends
from starlette.responses import JSONResponse

from core.errors.exception_logging import log_handled_exception
from core.errors.exceptions import StateError, ValidationError
from core.logging.trace import get_logger
from core.state.access import AccessAction
from features.api.runtime.access_dependencies import require_action_dependencies
from features.api.runtime.container.api_routers import ApiRouters
from features.api.runtime.context import ApiContext, resolve_api_context

__all__ = ("register_routes",)

LOGGER_NAME = "SoAI.features.api.plugin_backend_license_routes"
OPERATION_READ_BACKEND_LICENSE = "plugins.backend_license.read"


def register_routes(routers: ApiRouters) -> None:
    @routers.plugins.get(
        "/{plugin_name}/backend-license/{archive_sha256}",
        dependencies=require_action_dependencies(AccessAction.PLUGIN_READ),
    )
    async def get_backend_license(
        plugin_name: str,
        archive_sha256: str,
        api_context: ApiContext = Depends(resolve_api_context),
    ) -> JSONResponse:
        try:
            text = await api_context.dependencies.plugin_manager.read_backend_license(
                plugin_name, archive_sha256
            )
        except (
            StateError,
            ValidationError,
            OSError,
            UnicodeError,
            zipfile.BadZipFile,
        ) as exception:
            log_handled_exception(
                get_logger(LOGGER_NAME),
                exception,
                message="Optional backend license unavailable",
                operation=OPERATION_READ_BACKEND_LICENSE,
                details={"plugin": plugin_name},
                level="debug",
            )
            text = None
        return JSONResponse({"license_text": text}, headers={"Cache-Control": "no-store"})
