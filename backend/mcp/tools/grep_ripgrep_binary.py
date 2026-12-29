"""SoAI - Managed ripgrep binary resolution for MCP grep_files [backend/mcp/tools/grep_ripgrep_binary.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from collections.abc import Callable
from functools import partial
from typing import TYPE_CHECKING

from core.bootstrap.download_stream import BootstrapDownloadScope
from core.bootstrap.ripgrep_binary import ensure_ripgrep_installed, find_installed_ripgrep_binary
from core.concurrency.bounded_blocking import BoundedBlockingPool
from core.concurrency.bounded_pool_lifecycle import (
    resolve_lazy_bounded_pool,
    shutdown_lazy_bounded_pool,
)
from core.concurrency.cancellation_cleanup import cancellation_cleanup
from core.concurrency.deadlines import deadline_after
from core.concurrency.ephemeral_tasks import create_ephemeral_task
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.errors.exception_coercion import coerce_to_soai_error
from core.errors.exceptions import ServiceUnavailableError
from core.errors.unexpected_exceptions import HANDLED_RUNTIME_EXCEPTIONS
from core.meta.paths import get_repo_root
from core.timing.constants import (
    BACKGROUND_TIMEOUT_SEC,
    INTERACTIVE_TIMEOUT_SEC,
    RESPONSIVE_TIMEOUT_SEC,
)
from mcp.tools.error import tool_error_from_soai_error
from mcp.tools.offline_policy import build_offline_mode_error, is_offline_mode_enabled

if TYPE_CHECKING:
    from core.concurrency.deadlines import MonotonicDeadline
    from core.runtime.protocols import RuntimeFlagsViewProtocol

__all__ = ("RipgrepBinaryResolver",)

OPERATION_INSTALL_RIPGREP = "mcp.tools.grep_files.ripgrep_install"


class RipgrepBinaryResolver:
    def __init__(self, setup_pool_factory: Callable[[], BoundedBlockingPool]) -> None:
        self.slots = asyncio.BoundedSemaphore(4)
        self._setup_pool: BoundedBlockingPool | None = None
        self._setup_pool_factory = setup_pool_factory
        self._provisioning: asyncio.Task[str] | None = None
        self._optional_probe: asyncio.Task[str | None] | None = None
        self._closed = False

    async def find_installed(self, *, wait_for_slot: bool = True) -> str | None:
        if wait_for_slot:
            return await self._probe_installed(deadline_after(INTERACTIVE_TIMEOUT_SEC))
        probe_in_flight = self._optional_probe is not None and not self._optional_probe.done()
        if (
            self._closed
            or self.slots.locked()
            or (self._setup_pool is not None and self._setup_pool.semaphore.locked())
            or probe_in_flight
        ):
            return None
        deadline = deadline_after(RESPONSIVE_TIMEOUT_SEC)
        probe = create_ephemeral_task(
            self._probe_installed(deadline), name="mcp.ripgrep.optional_readiness"
        )
        self._optional_probe = probe
        async with asyncio.timeout_at(deadline.deadline_monotonic):
            return await asyncio.shield(probe)

    async def _probe_installed(self, deadline: MonotonicDeadline) -> str | None:
        async with asyncio.timeout_at(deadline.deadline_monotonic), self.slots:
            return await run_joined_thread_call(
                partial(find_installed_ripgrep_binary, deadline=deadline),
                get_repo_root(),
                task_name="mcp.ripgrep.readiness",
                retain_resources_until_complete=True,
                pool=self._resolve_setup_pool(),
                admission_deadline=deadline,
            )

    async def resolve(self, runtime_flags: RuntimeFlagsViewProtocol) -> str:
        if self._closed:
            raise ServiceUnavailableError("Ripgrep provisioning is shutting down.")
        repo_root = get_repo_root()
        if is_offline_mode_enabled(runtime_flags):
            binary_path = await self.find_installed()
            if binary_path is not None:
                return binary_path
            raise build_offline_mode_error(
                tool_name="grep_files",
                capability="managed ripgrep auto-install",
                url=None,
            )

        provisioning = self._provisioning
        if provisioning is None or provisioning.done():
            provisioning = create_ephemeral_task(
                self._provision(repo_root),
                name="mcp.ripgrep.provision",
            )
            self._provisioning = provisioning
        try:
            return await asyncio.shield(provisioning)
        except TimeoutError:
            raise
        except HANDLED_RUNTIME_EXCEPTIONS as exception:
            coerced = coerce_to_soai_error(exception, operation=OPERATION_INSTALL_RIPGREP)
            raise tool_error_from_soai_error(coerced, redact_unclassified=True) from exception

    async def shutdown(self) -> None:
        self._closed = True
        owners = [
            task
            for task in (self._provisioning, self._optional_probe)
            if task is not None and not task.done()
        ]
        try:
            if owners:
                await cancellation_cleanup(
                    asyncio.wait(owners),
                    propagate_cancellation=True,
                    retain_resources_until_complete=True,
                )
        finally:
            shutdown_lazy_bounded_pool(self._setup_pool)

    def _resolve_setup_pool(self) -> BoundedBlockingPool:
        if self._closed:
            raise ServiceUnavailableError("Ripgrep provisioning is shutting down.")
        self._setup_pool = resolve_lazy_bounded_pool(self._setup_pool, self._setup_pool_factory)
        return self._setup_pool

    async def _provision(self, repo_root: str) -> str:
        deadline = deadline_after(BACKGROUND_TIMEOUT_SEC)
        scope = BootstrapDownloadScope(asyncio.get_running_loop(), deadline)
        async with asyncio.timeout_at(deadline.deadline_monotonic), self.slots:
            return await run_joined_thread_call(
                partial(
                    ensure_ripgrep_installed,
                    lock_timeout_sec=INTERACTIVE_TIMEOUT_SEC,
                    download_scope=scope,
                ),
                repo_root,
                task_name="mcp.ripgrep.install",
                retain_resources_until_complete=True,
                pool=self._resolve_setup_pool(),
                admission_deadline=deadline,
            )
