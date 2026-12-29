"""SoAI - Managed IPC worker startup waiting [backend/core/ipc/managed_worker_startup.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import sys

from core.concurrency.cancellation_cleanup import uncancel_then_cleanup
from core.concurrency.ephemeral_tasks import create_ephemeral_task
from core.concurrency.task_groups import cancel_and_await
from core.errors.exceptions import ProcessError
from core.ipc.protocols import IpcConnectionWaitServerProtocol
from core.system.async_process_spawning import ManagedAsyncProcess, wait_for_managed_process_group
from core.system.native_runtime_probes import RuntimeStartupTimeoutError

__all__ = ("wait_for_worker_or_exit",)


async def wait_for_worker_or_exit(
    server: IpcConnectionWaitServerProtocol,
    *,
    worker_id: int,
    process: asyncio.subprocess.Process | ManagedAsyncProcess,
    diagnostic_log_path: str,
    startup_timeout_sec: float,
) -> None:
    worker_id_value = int(worker_id)
    timeout_value = max(0.1, float(startup_timeout_sec))
    wait_connected = create_ephemeral_task(
        server.wait_for_worker(worker_id_value, timeout_sec=timeout_value),
        log_exceptions=False,
    )
    wait_exited: asyncio.Task[int] | None = None
    try:
        wait_exited = create_ephemeral_task(
            (
                wait_for_managed_process_group(process.process)
                if isinstance(process, ManagedAsyncProcess)
                else process.wait()
            ),
            log_exceptions=False,
        )
        done, _ = await asyncio.wait(
            {wait_connected, wait_exited},
            return_when=asyncio.FIRST_COMPLETED,
            timeout=timeout_value,
        )
        if wait_connected in done:
            wait_connected.result()
            return
        if wait_exited in done:
            returncode = (
                process.process.returncode
                if isinstance(process, ManagedAsyncProcess)
                else process.returncode
            )
            if returncode is None:
                try:
                    returncode = int(wait_exited.result())
                except (ValueError, TypeError):
                    returncode = None
            raise ProcessError(
                "IPC worker exited before connecting.",
                operation="core.ipc.managed_worker.spawn.exited_before_connect",
                details={
                    "diagnostic_log_path": diagnostic_log_path,
                    "worker_id": worker_id_value,
                    "returncode": returncode,
                },
            )
        raise RuntimeStartupTimeoutError(
            "IPC worker did not connect within startup timeout.",
            operation="core.ipc.managed_worker.spawn.connect_timeout",
            details={
                "diagnostic_log_path": diagnostic_log_path,
                "worker_id": worker_id_value,
                "timeout_sec": timeout_value,
            },
        )
    finally:
        primary_exception = sys.exception()
        await uncancel_then_cleanup(
            cancel_and_await(
                (wait_connected, wait_exited),
                task_label="IPC worker connect wait tasks",
            )
        )
        for task in (wait_connected, wait_exited):
            if task is None or task.cancelled():
                continue
            exception = task.exception()
            if exception is not None:
                if primary_exception is None:
                    raise exception
                if exception is not primary_exception:
                    primary_exception.add_note(f"IPC startup wait also failed: {exception}")
