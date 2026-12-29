"""SoAI - Native systemd service ownership of the current process [backend/core/runtime/systemd_service_context.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.filesystem.text_read import read_text_if_exists
from core.platform.os import is_linux

if TYPE_CHECKING:
    from typing import Literal

__all__ = ("SystemdServiceContext", "current_systemd_service_context")

PROCESS_CGROUP_PATH = "/proc/self/cgroup"
SYSTEMD_USER_MANAGER_PATTERN = r"user@\d+\.service"


@dataclass(frozen=True, slots=True)
class SystemdServiceContext:
    unit_name: str
    manager: Literal["system", "user"]


def current_systemd_service_context() -> SystemdServiceContext | None:
    if not is_linux():
        return None
    content = read_text_if_exists(PROCESS_CGROUP_PATH)
    if content is None:
        return None
    for line in content.splitlines():
        hierarchy, _, remainder = line.partition(":")
        controllers, _, cgroup_path = remainder.partition(":")
        if hierarchy != "0" and controllers != "name=systemd":
            continue
        components = [component for component in cgroup_path.split("/") if component]
        services = [component for component in components if component.endswith(".service")]
        if not services or re.fullmatch(SYSTEMD_USER_MANAGER_PATTERN, services[-1]):
            return None
        manager: Literal["system", "user"] = (
            "user"
            if any(re.fullmatch(SYSTEMD_USER_MANAGER_PATTERN, component) for component in services)
            else "system"
        )
        return SystemdServiceContext(services[-1], manager)
    return None
