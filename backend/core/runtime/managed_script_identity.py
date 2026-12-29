"""SoAI - Managed Python entrypoint process identity [backend/core/runtime/managed_script_identity.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
from typing import TYPE_CHECKING

import psutil

from core.runtime.process_identity_signals import read_process_create_time_ms

if TYPE_CHECKING:
    from core.runtime.backend_process_tracking import BackendProcessIdentity

__all__ = ("find_managed_script_processes", "matches_managed_script")


def matches_managed_script(
    command_line: tuple[str, ...], executable_and_script: tuple[str, str]
) -> bool:
    return len(command_line) >= 2 and all(
        os.path.normcase(actual) == os.path.normcase(expected)
        for actual, expected in zip(command_line[:2], executable_and_script, strict=True)
    )


def find_managed_script_processes(
    executable_and_script: tuple[str, str],
) -> list[BackendProcessIdentity]:
    identities: list[BackendProcessIdentity] = []
    for process_id in psutil.pids():
        if process_id <= 0 or process_id == os.getpid():
            continue
        try:
            process = psutil.Process(process_id)
            created_at = read_process_create_time_ms(process)
            if matches_managed_script(tuple(process.cmdline()), executable_and_script) and (
                read_process_create_time_ms(psutil.Process(process_id)) == created_at
            ):
                identities.append({"pid": process_id, "createTimeMs": created_at})
        except (psutil.AccessDenied, psutil.NoSuchProcess):
            continue
    return identities
