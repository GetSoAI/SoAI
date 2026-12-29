"""SoAI - Identity-verified process tree termination [backend/core/runtime/process_identity_kill.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import os
import signal
import sys
from dataclasses import dataclass
from typing import TYPE_CHECKING

import psutil

from core.errors.exception_logging import log_exception
from core.errors.recoverable_exceptions import RECOVERABLE_EXCEPTIONS
from core.platform.os import is_linux
from core.runtime.process_descendants import list_process_descendants
from core.runtime.process_identity_signals import (
    process_identity_matches,
    send_signal_to_process_matching_identity_blocking,
)
from core.system.process_birth import read_linux_zombie_parent_pid

if TYPE_CHECKING:
    from core.logging.protocols import LoggerProtocol

__all__ = (
    "ProcessTreeKillResult",
    "force_kill_process_tree_matching_identity",
    "force_kill_process_tree_matching_identity_blocking",
    "is_verified_unreaped_exit",
)

OPERATION_CORE_RUNTIME_PROCESS_IDENTITY_KILL = (
    "core.runtime.process_identity_kill.kill_process_tree"
)


@dataclass(frozen=True, slots=True)
class ProcessTreeKillResult:
    success: bool
    process_not_found: bool
    identity_mismatched: bool


def is_verified_unreaped_exit(pid: int, expected_create_time_ms: int) -> bool:
    if not is_linux():
        return False
    try:
        process = psutil.Process(pid)
        if not process_identity_matches(process, expected_create_time_ms):
            return False
        parent_pid = read_linux_zombie_parent_pid(pid)
        if parent_pid is None or parent_pid <= 0 or parent_pid == os.getpid():
            return False
        return process_identity_matches(psutil.Process(pid), expected_create_time_ms)
    except (OSError, psutil.Error):
        return False


def _kill_identity_checked_process(process: psutil.Process, expected_create_time_ms: int) -> bool:
    result = send_signal_to_process_matching_identity_blocking(
        process,
        expected_create_time_ms,
        signal.SIGTERM if sys.platform == "win32" else signal.SIGKILL,
    )
    if result.process_not_found:
        raise psutil.NoSuchProcess(process.pid)
    return result.success


def force_kill_process_tree_matching_identity_blocking(
    pid: int,
    expected_create_time_ms: int,
    name_for_logging: str,
    logger: LoggerProtocol,
    *,
    allow_unreaped_exit: bool = False,
) -> ProcessTreeKillResult:
    if pid <= 0:
        return ProcessTreeKillResult(
            success=False,
            process_not_found=False,
            identity_mismatched=False,
        )
    logger.debug(
        "Attempting process cleanup for '%s' (PID: %s).",
        name_for_logging,
        pid,
    )
    try:
        parent = psutil.Process(pid)
        if not process_identity_matches(parent, expected_create_time_ms):
            return _identity_mismatch_result(pid, name_for_logging, logger)
        children = list_process_descendants(parent)
        parent_identity_mismatched = not process_identity_matches(
            parent,
            expected_create_time_ms,
        )
        killed_processes: list[psutil.Process] = []
        parent_not_found = False
        if not parent_identity_mismatched:
            try:
                if not _kill_identity_checked_process(parent, expected_create_time_ms):
                    parent_identity_mismatched = True
                else:
                    killed_processes.append(parent)
            except psutil.NoSuchProcess:
                parent_not_found = True
        for child, child_create_time_ms in children:
            try:
                if _kill_identity_checked_process(child, child_create_time_ms):
                    killed_processes.append(child)
            except psutil.NoSuchProcess:
                continue
        if parent_identity_mismatched and not killed_processes:
            return _identity_mismatch_result(pid, name_for_logging, logger)
        if parent_not_found and not killed_processes:
            logger.debug(
                "Process with PID %s for '%s' not found via psutil. It may have already terminated.",
                pid,
                name_for_logging,
            )
            return ProcessTreeKillResult(
                success=True,
                process_not_found=True,
                identity_mismatched=False,
            )
        _, remaining_processes = psutil.wait_procs(killed_processes, timeout=3.0)
        if remaining_processes and allow_unreaped_exit and is_linux():
            expected_times = {child.pid: created for child, created in children}
            expected_times[pid] = expected_create_time_ms
            remaining_processes = [
                member
                for member in remaining_processes
                if not is_verified_unreaped_exit(member.pid, expected_times[member.pid])
            ]
        if remaining_processes:
            logger.error(
                "Identity-verified process cleanup for '%s' left %s processes running.",
                name_for_logging,
                len(remaining_processes),
            )
            return ProcessTreeKillResult(
                success=False,
                process_not_found=False,
                identity_mismatched=False,
            )
        logger.info(
            "Identity-verified process cleanup completed for '%s' (PID: %s).",
            name_for_logging,
            pid,
        )
        return ProcessTreeKillResult(
            success=True,
            process_not_found=False,
            identity_mismatched=False,
        )
    except psutil.AccessDenied as exception:
        log_exception(
            logger,
            exception,
            message=f"Access denied during identity-verified process cleanup for PID {pid}",
            operation=OPERATION_CORE_RUNTIME_PROCESS_IDENTITY_KILL,
        )
        return ProcessTreeKillResult(
            success=False,
            process_not_found=False,
            identity_mismatched=False,
        )
    except psutil.NoSuchProcess:
        logger.debug(
            "Process with PID %s for '%s' not found via psutil. It may have already terminated.",
            pid,
            name_for_logging,
        )
        return ProcessTreeKillResult(
            success=True,
            process_not_found=True,
            identity_mismatched=False,
        )
    except RECOVERABLE_EXCEPTIONS as exception:
        log_exception(
            logger,
            exception,
            message=f"Failed to kill identity-verified process tree for PID {pid}",
            operation=OPERATION_CORE_RUNTIME_PROCESS_IDENTITY_KILL,
        )
        return ProcessTreeKillResult(
            success=False,
            process_not_found=False,
            identity_mismatched=False,
        )


def _identity_mismatch_result(
    pid: int,
    name_for_logging: str,
    logger: LoggerProtocol,
) -> ProcessTreeKillResult:
    logger.warning(
        "Process identity mismatch for '%s' (PID: %s); refusing to kill.",
        name_for_logging,
        pid,
    )
    return ProcessTreeKillResult(
        success=False,
        process_not_found=False,
        identity_mismatched=True,
    )


async def force_kill_process_tree_matching_identity(
    pid: int | None,
    expected_create_time_ms: int,
    name_for_logging: str,
    logger: LoggerProtocol,
    *,
    allow_unreaped_exit: bool = False,
) -> ProcessTreeKillResult:
    if not pid:
        logger.warning("Cannot force-kill '%s': Invalid PID (None or 0).", name_for_logging)
        return ProcessTreeKillResult(
            success=False,
            process_not_found=False,
            identity_mismatched=False,
        )
    return await asyncio.to_thread(
        force_kill_process_tree_matching_identity_blocking,
        pid,
        expected_create_time_ms,
        name_for_logging,
        logger,
        allow_unreaped_exit=allow_unreaped_exit,
    )
