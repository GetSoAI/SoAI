"""SoAI - Identity-bound control of handed-off systemd services [backend/core/system/systemd_service_control.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
import re
from dataclasses import dataclass

import psutil

from core.errors.exceptions import StateError
from core.runtime.process_identity_signals import (
    process_identity_matches,
    read_process_create_time_ms,
)
from core.runtime.systemd_service_context import SystemdServiceContext
from core.system.commands import run_argv_capture
from core.system.systemd_process_handoff import (
    SYSTEMD_SERVICE_MANAGER_ENV,
    SYSTEMD_SERVICE_UNIT_ENV,
)
from core.timing.constants import CONTROL_TIMEOUT_SEC, LONG_REQUEST_TIMEOUT_SEC

__all__ = (
    "StartedSystemdProcess",
    "read_handoff_systemd_service_context",
    "start_systemd_service",
    "systemd_service_is_running",
    "stop_started_systemd_service",
)


@dataclass(frozen=True, slots=True)
class StartedSystemdProcess:
    context: SystemdServiceContext
    pid: int
    process_create_time_ms: int


def read_handoff_systemd_service_context() -> SystemdServiceContext | None:
    environment = os.environ.copy()
    unit = environment.get(SYSTEMD_SERVICE_UNIT_ENV)
    manager = environment.get(SYSTEMD_SERVICE_MANAGER_ENV)
    if unit is None and manager is None:
        return None
    if (
        unit is None
        or re.fullmatch(r"[A-Za-z0-9:_.@\\-]+\.service", unit) is None
        or manager not in ("system", "user")
    ):
        raise StateError("The updater's original service identity is invalid.")
    return SystemdServiceContext(unit, "user" if manager == "user" else "system")


def _service_command(context: SystemdServiceContext, arguments: list[str]) -> list[str]:
    return [
        "systemctl",
        *(["--user"] if context.manager == "user" else []),
        "--no-ask-password",
        *arguments,
        "--",
        context.unit_name,
    ]


def _service_main_pid(context: SystemdServiceContext) -> int:
    result = run_argv_capture(
        _service_command(context, ["show", "--property=MainPID"]),
        timeout=CONTROL_TIMEOUT_SEC,
        check=True,
    )
    match = re.fullmatch(r"MainPID=([0-9]+)\s*", result.stdout)
    if match is None:
        raise StateError("The service manager did not report the application process identity.")
    return int(match.group(1))


def start_systemd_service(context: SystemdServiceContext) -> StartedSystemdProcess:
    if _service_main_pid(context) != 0:
        raise StateError("The application service is already running; startup was not repeated.")
    run_argv_capture(
        _service_command(context, ["start"]), timeout=LONG_REQUEST_TIMEOUT_SEC, check=True
    )
    pid = _service_main_pid(context)
    if pid <= 0:
        raise StateError("The application service exited before its startup could be observed.")
    try:
        identity = read_process_create_time_ms(psutil.Process(pid))
    except psutil.Error as exception:
        raise StateError(
            "The application service process identity could not be verified."
        ) from exception
    return StartedSystemdProcess(context, pid, identity)


def systemd_service_is_running(service: StartedSystemdProcess) -> bool:
    if _service_main_pid(service.context) != service.pid:
        return False
    try:
        process = psutil.Process(service.pid)
        return process.is_running() and process_identity_matches(
            process, service.process_create_time_ms
        )
    except psutil.NoSuchProcess:
        return False


def stop_started_systemd_service(service: StartedSystemdProcess) -> None:
    current_pid = _service_main_pid(service.context)
    if current_pid != 0 and (current_pid != service.pid or not systemd_service_is_running(service)):
        raise StateError("The application service identity changed; cleanup requires recovery.")
    run_argv_capture(
        _service_command(service.context, ["stop"]), timeout=LONG_REQUEST_TIMEOUT_SEC, check=True
    )
    if _service_main_pid(service.context) != 0:
        raise StateError("The application service remains running; rollback was not attempted.")
