"""SoAI - Plugin download and filesystem safety manager [backend/plugins/state/transfers.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass

import httpx2

from core.concurrency.cancellation import TaskCancelledError
from core.di.validation import require_dependencies
from core.errors.exception_coercion import coerce_to_soai_error
from core.errors.exception_logging import log_exception
from core.errors.unexpected_exceptions import HANDLED_RUNTIME_EXCEPTIONS
from core.filesystem.operation_errors import build_filesystem_operation_error
from core.logging.trace import TraceLogger
from core.network.urls import redact_url_for_logging
from core.progress.formatting import format_transfer_details
from core.runtime.network_policy import OfflineModeError
from core.runtime.request_context import RequestContext
from core.tasks.protocols import CancellationTokenScopeCallable
from core.types.protocols import HttpClientProtocol
from plugins.action_response import PluginActionResponse
from plugins.protocols_internal.runtime.internal_protocols import (
    PluginDownloadManagerProtocol,
)
from plugins.protocols_internal.task_progress.internal_protocols import TaskProgressSenderProtocol
from plugins.state.download_execution import execute_plugin_download
from plugins.state.download_failures import classify_plugin_http_failure
from plugins.state.download_online_mode import build_plugin_download_offline_mode_response
from plugins.state.download_request_validation import prepare_plugin_download

__all__ = (
    "PluginDownloadAgent",
    "PluginDownloadAgentDependencies",
)

OPERATION_PLUGIN_STATE_DOWNLOAD_AGENT_DOWNLOAD_PACKAGE = (
    "plugin_state.download_agent.download_package"
)


@dataclass(frozen=True, slots=True)
class PluginDownloadAgentDependencies:
    temp_directory: str
    logger: TraceLogger
    cancellation_token_scope: CancellationTokenScopeCallable

    def __post_init__(self) -> None:
        require_dependencies(
            owner="PluginDownloadAgentDependencies",
            cancellation_token_scope=self.cancellation_token_scope,
            logger=self.logger,
            temp_directory=self.temp_directory,
        )


class PluginDownloadAgent:
    def __init__(self, deps: PluginDownloadAgentDependencies) -> None:
        self._deps = deps

    async def download_package(
        self,
        manager: PluginDownloadManagerProtocol,
        url: str,
        context: RequestContext | None,
        http_client: HttpClientProtocol,
        *,
        progress: TaskProgressSenderProtocol | None = None,
    ) -> PluginActionResponse:
        operation = "plugin_state.download_agent.download_package"
        try:
            prep = await prepare_plugin_download(
                manager,
                url,
                enforce_initial_network_policy=False,
            )
            if isinstance(prep, PluginActionResponse):
                return prep
            if progress is not None:
                await progress(1, "Preparing plugin download")

            async def on_progress(
                bytes_written: int,
                declared_total: int | None,
                bytes_per_second: float,
                eta_seconds: float,
            ) -> None:
                if progress is None:
                    return
                percent = 5
                if declared_total is not None and declared_total > 0:
                    percent = max(5, min(90, int(bytes_written / declared_total * 90)))
                details = format_transfer_details(
                    bytes_written, declared_total, speed=bytes_per_second, eta_seconds=eta_seconds
                )
                await progress(percent, f"Downloading {prep.filename}", details)

            return await execute_plugin_download(
                manager=manager,
                prep=prep,
                temp_directory=self._deps.temp_directory,
                cancellation_token_scope=self._deps.cancellation_token_scope,
                logger=self._deps.logger,
                context=context,
                http_client=http_client,
                on_progress=on_progress if progress is not None else None,
            )
        except TaskCancelledError:
            return PluginActionResponse(
                success=False,
                status_code=499,
                error_type="cancelled",
                error_message="Plugin download was cancelled.",
            )
        except OfflineModeError as exception:
            return build_plugin_download_offline_mode_response(exception)
        except (httpx2.HTTPStatusError, httpx2.RequestError) as exception:
            error_type, status_code = classify_plugin_http_failure(exception)
            return PluginActionResponse(
                success=False,
                status_code=status_code,
                error_type=error_type,
                error_message=(
                    f"Download failed. Server responded with status {status_code}."
                    if isinstance(exception, httpx2.HTTPStatusError)
                    else "The download server could not be reached. Check the URL and network, then retry."
                ),
            )
        except OSError as exception:
            failure = build_filesystem_operation_error(exception)
            return PluginActionResponse(
                success=False,
                status_code=failure.http_status,
                error_type=str(failure.code),
                error_message=failure.public_message,
            )
        except HANDLED_RUNTIME_EXCEPTIONS as exception:
            coerced = coerce_to_soai_error(exception, operation=operation)
            log_exception(
                self._deps.logger,
                coerced,
                message="Unexpected error during plugin download.",
                operation=OPERATION_PLUGIN_STATE_DOWNLOAD_AGENT_DOWNLOAD_PACKAGE,
                details={"url": redact_url_for_logging(url)},
            )
            return PluginActionResponse(
                success=False,
                status_code=500,
                error_type="plugin_download_failed",
                error_message="The plugin download could not finish. Check Tasks and server diagnostics before retrying.",
            )
