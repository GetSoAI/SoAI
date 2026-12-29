"""SoAI - Qualified image backend stop evidence [backend/plugins/worker/image_runtime_retirement.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

import psutil

from core.errors.exception_logging import log_exception
from core.errors.unexpected_exceptions import HANDLED_RUNTIME_EXCEPTIONS
from core.logging.trace import get_logger
from core.media.image_request_errors import build_image_service_unavailable_error
from core.plugins.protocols_instance import PluginInstanceProtocol
from core.runtime.backend_process_tracking import (
    BackendProcessIdentity,
    normalize_backend_process_pids,
    resolve_backend_process_identities,
)
from core.runtime.graceful_stop_attempt import attempt_graceful_plugin_stop
from core.timing.constants import CONTROL_TIMEOUT_SEC

if TYPE_CHECKING:
    from core.plugins.protocols_database import DatabasePluginsProtocol

__all__ = (
    "capture_image_backend_identities",
    "confirm_image_backend_retained",
    "stop_image_backend",
)


LOGGER_NAME = "SoAI.plugins.worker.image_runtime_retirement"
OPERATION_PLUGINS_WORKER_IMAGE_BACKEND_STOP = "plugins.worker.image_backend_stop"
OPERATION_PLUGINS_WORKER_IMAGE_BACKEND_CONFIRM = "plugins.worker.image_backend_confirm"
_CONFIRMATION_FAILURES: tuple[type[Exception], ...] = (
    TimeoutError,
    psutil.Error,
    *HANDLED_RUNTIME_EXCEPTIONS,
)


async def _read_image_backend_identities(
    plugin: PluginInstanceProtocol,
) -> list[BackendProcessIdentity]:
    async with asyncio.timeout(CONTROL_TIMEOUT_SEC):
        pids = normalize_backend_process_pids(await plugin.get_backend_process_pids())
        identities = await asyncio.to_thread(
            resolve_backend_process_identities,
            pids,
            plugin_name=plugin.plugin_name,
            logger=get_logger(LOGGER_NAME),
        )
    return identities if len(identities) == len(pids) else []


async def capture_image_backend_identities(
    plugin: PluginInstanceProtocol, database: DatabasePluginsProtocol
) -> list[BackendProcessIdentity]:
    persisted = await database.get_runtime_processes(plugin.plugin_name)
    try:
        current = await _read_image_backend_identities(plugin)
    except _CONFIRMATION_FAILURES as exception:
        raise build_image_service_unavailable_error(
            "The image backend process could not be verified. Reload the model and submit again.",
            reason="image_backend_unavailable",
        ) from exception
    if not current:
        raise build_image_service_unavailable_error(
            "The image backend has no verified running process. Reload the model and submit again.",
            reason="image_backend_unavailable",
        )
    persisted_by_pid = {identity["pid"]: identity for identity in persisted}
    if any(persisted_by_pid.get(identity["pid"], identity) != identity for identity in current):
        raise build_image_service_unavailable_error(
            "The image backend process identity changed. Reload the model and submit again.",
            reason="image_backend_unavailable",
        )
    newly_verified = [identity for identity in current if identity["pid"] not in persisted_by_pid]
    if not newly_verified:
        return persisted
    owned = [*persisted, *newly_verified]
    await database.set_runtime_processes(plugin.plugin_name, owned)
    return owned


async def stop_image_backend(plugin: PluginInstanceProtocol) -> bool:
    logger = get_logger(LOGGER_NAME)
    try:
        attempt = await attempt_graceful_plugin_stop(
            plugin,
            plugin_name=plugin.plugin_name,
            graceful_budget_sec=float(CONTROL_TIMEOUT_SEC),
            logger=logger,
        )
        return attempt.succeeded
    except HANDLED_RUNTIME_EXCEPTIONS as exception:
        log_exception(
            logger,
            exception,
            message="Image backend termination remains unresolved; retaining its owner.",
            operation=OPERATION_PLUGINS_WORKER_IMAGE_BACKEND_STOP,
            details={"plugin_name": plugin.plugin_name},
            level="warning",
        )
        return False


async def confirm_image_backend_retained(
    plugin: PluginInstanceProtocol, owned: list[BackendProcessIdentity]
) -> bool:
    if not owned:
        return False
    logger = get_logger(LOGGER_NAME)
    try:
        current = await _read_image_backend_identities(plugin)
    except _CONFIRMATION_FAILURES as exception:
        log_exception(
            logger,
            exception,
            message="Image backend ownership could not be confirmed; retiring its runtime.",
            operation=OPERATION_PLUGINS_WORKER_IMAGE_BACKEND_CONFIRM,
            details={"plugin_name": plugin.plugin_name},
            level="warning",
        )
        return False
    live = {(identity["pid"], identity["createTimeMs"]) for identity in current}
    return all((identity["pid"], identity["createTimeMs"]) in live for identity in owned)
