"""SoAI - Playwright Chromium installation helpers [backend/core/browser/playwright_installation.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
import sys
from typing import TYPE_CHECKING

from core.bootstrap.disk_reservation_provider import create_bootstrap_disk_reservation_provider
from core.bootstrap.playwright_browser_state import (
    is_expected_chromium_installed,
    prune_stale_browser_directories,
)
from core.bootstrap.runtime_directories import (
    PIP_CACHE_DIR_ENV,
    PLAYWRIGHT_BROWSERS_PATH_ENV,
    ensure_runtime_directory_environment,
)
from core.browser.playwright_driver_commands import build_playwright_install_command
from core.concurrency.bounded_blocking import (
    BoundedBlockingPool,
    BoundedBlockingTimeoutBase,
    create_bounded_thread_pool,
)
from core.concurrency.bounded_pool_lifecycle import (
    resolve_lazy_bounded_pool,
    shutdown_lazy_bounded_pool,
)
from core.concurrency.cancellation import CancellationToken
from core.concurrency.deadlines import deadline_after
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.config.byte_sizes import GIB_BYTES
from core.errors.exceptions import ProcessError
from core.files.locking import guarded_file_lock
from core.hardware.disk_reservation_records import DiskSpaceReservationRequest
from core.logging.trace import get_logger
from core.system.commands import run_argv_capture
from core.validation.integers import is_strict_int

if TYPE_CHECKING:
    from core.bootstrap.install_diagnostics import InstallDiagnostics
    from core.concurrency.deadlines import MonotonicDeadline
    from core.hardware.protocols_storage import DiskSpaceReservationLeaseProtocol

__all__ = (
    "install_chromium",
    "install_chromium_async",
    "reserve_chromium_installation_space",
    "should_retry_install_after_launch_error",
    "shutdown_playwright_install_executor",
)

LOGGER_NAME = "SoAI.core.browser.playwright_installation"

_PLAYWRIGHT_INSTALL_EXECUTOR_WORKERS: int = 1
_CHROMIUM_INSTALLATION_BYTES = 2 * GIB_BYTES
_CHROMIUM_DOWNLOAD_TEMP_BYTES = GIB_BYTES
_OPERATION_CHROMIUM_STORAGE = "core.browser.playwright_installation.storage"


class _PlaywrightInstallExecutorState:
    executor: BoundedBlockingPool | None = None


def should_retry_install_after_launch_error(exception: Exception) -> bool:
    message = str(exception)
    lowered = message.lower()
    return "executable doesn't exist" in lowered or "playwright install" in lowered


def _compute_chromium_install_lock_path(*, browsers_path: str) -> str:
    if not isinstance(browsers_path, str) or not browsers_path.strip():
        raise ProcessError(
            "browsers_path must be a non-empty string",
            operation="core.browser.playwright_installation.compute_chromium_install_lock_path",
        )
    return os.path.join(os.path.abspath(browsers_path), "chromium.install.lock")


def reserve_chromium_installation_space(
    repo_root_path: str,
    *,
    browsers_path: str,
    temp_path: str,
    deadline: MonotonicDeadline | None = None,
) -> DiskSpaceReservationLeaseProtocol:
    return create_bootstrap_disk_reservation_provider(repo_root_path).reserve_many_disk_spaces(
        deadline=deadline,
        requests=(
            DiskSpaceReservationRequest(
                path=browsers_path,
                required_bytes=_CHROMIUM_INSTALLATION_BYTES,
                operation=_OPERATION_CHROMIUM_STORAGE,
                details={"allocation": "browser_installation"},
            ),
            DiskSpaceReservationRequest(
                path=temp_path,
                required_bytes=_CHROMIUM_DOWNLOAD_TEMP_BYTES,
                operation=_OPERATION_CHROMIUM_STORAGE,
                details={"allocation": "browser_download"},
            ),
        ),
    )


def install_chromium(
    *,
    python_executable: str,
    repo_root_path: str,
    timeout_sec: int,
    browsers_path: str | None = None,
    diagnostics: InstallDiagnostics | None = None,
    deadline: MonotonicDeadline | None = None,
    cancellation: CancellationToken | None = None,
) -> None:
    if not isinstance(python_executable, str) or not python_executable.strip():
        raise ProcessError(
            "python_executable must be a non-empty string",
            operation="core.browser.playwright_installation.install_chromium",
        )
    if not is_strict_int(timeout_sec) or timeout_sec < 1:
        raise ProcessError(
            "timeout_sec must be an integer >= 1",
            operation="core.browser.playwright_installation.install_chromium",
        )
    if not isinstance(repo_root_path, str) or not repo_root_path.strip():
        raise ProcessError(
            "repo_root_path must be a non-empty string",
            operation="core.browser.playwright_installation.install_chromium",
        )

    runtime_directories = ensure_runtime_directory_environment(repo_root_path)
    if browsers_path is None:
        browsers_path = runtime_directories.playwright_browsers_path
    lock_path = _compute_chromium_install_lock_path(browsers_path=browsers_path)

    install_deadline = deadline if deadline is not None else deadline_after(timeout_sec)
    with guarded_file_lock(
        lock_path,
        timeout=install_deadline.remaining_seconds(),
        on_timeout=ProcessError(
            f"Timed out waiting for Chromium install lock after {timeout_sec}s",
            operation="core.browser.playwright_installation.install_chromium.lock_timeout",
            details={"lock_path": lock_path, "timeout_sec": timeout_sec},
        ),
    ):
        if is_expected_chromium_installed(browsers_path=browsers_path):
            return

        install_command = build_playwright_install_command(
            python_executable=python_executable, ceiling=install_deadline
        )
        argv = install_command.argv

        env = dict(os.environ)
        env.update(install_command.environment)
        env[PLAYWRIGHT_BROWSERS_PATH_ENV] = browsers_path
        env[PIP_CACHE_DIR_ENV] = runtime_directories.pip_cache_path
        if sys.platform == "win32":
            env["PLAYWRIGHT_SKIP_BROWSER_GC"] = "1"
        if sys.platform.startswith("linux"):
            if "DEBIAN_FRONTEND" not in env:
                env["DEBIAN_FRONTEND"] = "noninteractive"

        with reserve_chromium_installation_space(
            repo_root_path,
            browsers_path=browsers_path,
            temp_path=runtime_directories.temp_path,
            deadline=install_deadline,
        ):
            remaining_timeout_sec = install_deadline.remaining_seconds()
            if remaining_timeout_sec <= 0:
                raise ProcessError(
                    "Playwright Chromium install deadline expired before the installer could start.",
                    operation="core.browser.playwright_installation.install_chromium",
                )
            result = run_argv_capture(
                argv,
                timeout=remaining_timeout_sec,
                deadline=install_deadline,
                cancellation_token=cancellation,
                env=env,
                cwd=os.path.abspath(repo_root_path),
                encoding="utf-8",
                errors="replace",
                check=False,
            )
        if diagnostics is not None:
            diagnostics.record_command_result("playwright", result)
        if result.return_code != 0:
            raise ProcessError(
                f"Playwright Chromium install failed with code {result.return_code}",
                operation="core.browser.playwright_installation.install_chromium",
                details={
                    "argv": argv,
                    "browsers_path": browsers_path,
                    "stdout": (result.stdout or "").strip(),
                    "stderr": (result.stderr or "").strip(),
                },
            )
        if not is_expected_chromium_installed(browsers_path=browsers_path):
            raise ProcessError(
                "Playwright Chromium installation did not produce the required browser runtime.",
                operation="core.browser.playwright_installation.install_chromium",
            )
        prune_outcome = prune_stale_browser_directories(browsers_path=browsers_path)
        logger = get_logger(LOGGER_NAME)
        if prune_outcome.removed_directories:
            logger.info(
                "Pruned stale Playwright browser directories: %s",
                ", ".join(prune_outcome.removed_directories),
            )
        if prune_outcome.retained_directories:
            logger.info(
                "Retained Playwright browser revisions without safe removal evidence: %s",
                ", ".join(prune_outcome.retained_directories),
            )
        if prune_outcome.failed_directories:
            logger.warning(
                "Failed to prune stale Playwright browser directories: %s",
                ", ".join(prune_outcome.failed_directories),
            )


def _create_playwright_install_executor() -> BoundedBlockingPool:
    return create_bounded_thread_pool(
        label="playwright_install",
        max_workers=_PLAYWRIGHT_INSTALL_EXECUTOR_WORKERS,
        max_in_flight=_PLAYWRIGHT_INSTALL_EXECUTOR_WORKERS,
        thread_name_prefix="soai-pw-install",
    )


def _get_playwright_install_executor() -> BoundedBlockingPool:
    executor = resolve_lazy_bounded_pool(
        _PlaywrightInstallExecutorState.executor,
        _create_playwright_install_executor,
    )
    _PlaywrightInstallExecutorState.executor = executor
    return executor


async def install_chromium_async(
    *,
    python_executable: str,
    repo_root_path: str,
    timeout_sec: int,
) -> None:
    deadline = deadline_after(timeout_sec)
    cancellation = CancellationToken("playwright-chromium-installation")

    def _blocking_install() -> None:
        install_chromium(
            python_executable=python_executable,
            repo_root_path=repo_root_path,
            timeout_sec=timeout_sec,
            deadline=deadline,
            cancellation=cancellation,
        )

    def _cancel_install() -> None:
        cancellation.cancel("Chromium installation was cancelled.")

    try:
        await run_joined_thread_call(
            _blocking_install,
            pool=_get_playwright_install_executor(),
            admission_deadline=deadline,
            task_name="playwright-chromium-installation",
            on_cancel=_cancel_install,
            retain_resources_until_complete=True,
        )
    except BoundedBlockingTimeoutBase as exception:
        raise ProcessError(
            f"Playwright Chromium install timed out after {timeout_sec}s",
            operation="core.browser.playwright_installation.install_chromium_async",
            details={"timeout_sec": timeout_sec},
        ) from exception


def shutdown_playwright_install_executor() -> None:
    executor = _PlaywrightInstallExecutorState.executor
    shutdown_lazy_bounded_pool(executor)
    _PlaywrightInstallExecutorState.executor = None
