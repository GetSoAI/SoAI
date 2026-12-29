"""SoAI - Independent systemd scopes for service process handoffs [backend/core/system/systemd_process_handoff.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import re
import shutil

from core.errors.exceptions import StateError
from core.runtime.systemd_service_context import current_systemd_service_context
from core.system.commands import run_argv_capture

__all__ = (
    "SYSTEMD_SERVICE_UNIT_ENV",
    "SYSTEMD_SERVICE_MANAGER_ENV",
    "prepare_systemd_process_handoff",
)

SYSTEMD_SERVICE_UNIT_ENV = "SOAI_SYSTEMD_SERVICE_UNIT"
SYSTEMD_SERVICE_MANAGER_ENV = "SOAI_SYSTEMD_SERVICE_MANAGER"
SERVICE_MANAGER_QUERY_TIMEOUT_SECONDS = 10


def prepare_systemd_process_handoff(command: list[str], environment: dict[str, str]) -> list[str]:
    if not command:
        raise ValueError("A service process handoff requires a non-empty command.")
    context = current_systemd_service_context()
    if context is None:
        return command
    executable = shutil.which("systemd-run")
    if executable is None:
        raise StateError("The service manager cannot launch an independent updater process.")
    version = run_argv_capture(
        [executable, "--version"], timeout=SERVICE_MANAGER_QUERY_TIMEOUT_SECONDS, check=True
    )
    match = re.match(r"systemd ([0-9]+)\b", version.stdout)
    if match is None or int(match.group(1)) < 206:
        raise StateError("The service manager cannot launch an independent updater process.")
    manager_version = int(match.group(1))
    scoped_command = [executable, "--scope", "--no-ask-password"]
    if manager_version >= 219:
        scoped_command.append("--quiet")
    if manager_version >= 254:
        scoped_command.append("--expand-environment=no")
    if context.manager == "user":
        scoped_command.append("--user")
    environment[SYSTEMD_SERVICE_UNIT_ENV] = context.unit_name
    environment[SYSTEMD_SERVICE_MANAGER_ENV] = context.manager
    for name in ("INVOCATION_ID", "NOTIFY_SOCKET", "WATCHDOG_PID", "WATCHDOG_USEC"):
        environment.pop(name, None)
    return [*scoped_command, "--", *command]
