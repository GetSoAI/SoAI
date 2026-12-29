"""SoAI - Plugin loopback listener process helpers [backend/plugin_sdk/contracts/loopback_listener_processes.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from core.concurrency.joined_thread_call import run_joined_thread_call
from core.runtime.loopback_listener_identity import (
    LoopbackListenerIdentity,
    LoopbackListenerResolution,
    resolve_verified_loopback_listener_identity,
)
from core.runtime.managed_script_identity import find_managed_script_processes
from core.runtime.process_identity_termination import terminate_process_matching_identity

if TYPE_CHECKING:
    from core.logging.protocols import LoggerProtocol

__all__ = (
    "LoopbackListenerIdentity",
    "LoopbackListenerResolution",
    "reconcile_managed_script_processes",
    "resolve_verified_loopback_listener_identity",
    "terminate_verified_loopback_listener",
)


async def reconcile_managed_script_processes(
    executable_and_script: tuple[str, str],
    *,
    plugin_name: str,
    logger: LoggerProtocol,
    graceful_timeout_sec: float,
    force_timeout_sec: float,
) -> bool:
    identities = await run_joined_thread_call(
        find_managed_script_processes, executable_and_script, task_name=f"{plugin_name}-processes"
    )
    async with asyncio.TaskGroup() as tasks:
        terminations = [
            tasks.create_task(
                terminate_process_matching_identity(
                    identity["pid"],
                    identity["createTimeMs"],
                    plugin_name,
                    logger,
                    graceful_timeout_sec=graceful_timeout_sec,
                    force_timeout_sec=force_timeout_sec,
                )
            )
            for identity in identities
        ]
    return all(termination.result().terminated for termination in terminations)


async def terminate_verified_loopback_listener(
    identity: LoopbackListenerIdentity,
    *,
    plugin_name: str,
    logger: LoggerProtocol,
    graceful_timeout_sec: float = 10.0,
    force_timeout_sec: float = 10.0,
) -> bool:
    result = await terminate_process_matching_identity(
        identity.pid,
        identity.create_time_ms,
        plugin_name,
        logger,
        graceful_timeout_sec=graceful_timeout_sec,
        force_timeout_sec=force_timeout_sec,
    )
    return result.terminated
