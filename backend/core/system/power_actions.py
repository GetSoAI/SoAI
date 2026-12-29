"""SoAI - System power action helpers [backend/core/system/power_actions.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING

from core.errors.exceptions import ValidationError
from core.platform import os
from core.system.power_operations import PowerOperationAction

if TYPE_CHECKING:
    from core.system.protocols import CommandExecutorProtocol

__all__ = (
    "PowerAction",
    "SystemActionCommand",
    "build_system_action_command",
    "execute_system_action",
    "build_power_terminal_action",
    "resolve_power_action",
)


class PowerAction(str, Enum):
    SHUTDOWN = "shutdown"
    REBOOT = "reboot"
    SUSPEND = "suspend"
    HIBERNATE = "hibernate"


def resolve_power_action(action: PowerOperationAction) -> PowerAction:
    mapping = {
        PowerOperationAction.HOST_SHUTDOWN: PowerAction.SHUTDOWN,
        PowerOperationAction.HOST_REBOOT: PowerAction.REBOOT,
        PowerOperationAction.HOST_SUSPEND: PowerAction.SUSPEND,
        PowerOperationAction.HOST_HIBERNATE: PowerAction.HIBERNATE,
    }
    resolved = mapping.get(action)
    if resolved is None:
        raise ValidationError(
            "Power operation action is not a host action.",
            details={"action": action.value},
        )
    return resolved


def build_power_terminal_action(
    action: PowerAction,
    *,
    force: bool,
    is_windows: bool,
    is_linux: bool,
    is_macos: bool,
) -> tuple[str, list[str]]:
    is_windows = bool(is_windows)
    is_linux = bool(is_linux)
    is_macos = bool(is_macos)

    if sum((is_windows, is_linux, is_macos)) != 1:
        raise ValidationError(
            "Host power actions require a supported runtime platform.",
            details={"action": action.value},
        )

    if is_windows and action is PowerAction.SUSPEND:
        raise ValidationError(
            "System suspend is not supported on Windows.",
            details={"action": action.value, "platform": "Windows"},
        )
    if is_macos and action is PowerAction.HIBERNATE:
        raise ValidationError(
            "System hibernate is not supported on macOS.",
            details={"action": action.value, "platform": "macOS"},
        )
    if is_macos and force:
        raise ValidationError(
            "Forced host power actions are not supported on macOS.",
            details={"action": action.value, "platform": "macOS"},
        )

    if action in {PowerAction.SUSPEND, PowerAction.HIBERNATE}:
        args: list[str] = []
        if is_windows and action is PowerAction.HIBERNATE and force:
            args = ["/f"]
        elif is_linux:
            args = (["--force"] if force else []) + ["--no-block"]
        return (action.value, args)

    if action is PowerAction.SHUTDOWN:
        if is_windows:
            args = ["/s", "/t", "0"] + (["/f"] if force else [])
            return (PowerAction.SHUTDOWN.value, args)
        if is_linux:
            args = (["--force"] if force else []) + ["--no-block"]
            return (PowerAction.SHUTDOWN.value, args)
        if is_macos:
            return (PowerAction.SHUTDOWN.value, [])
        return (PowerAction.SHUTDOWN.value, [])

    if action is PowerAction.REBOOT:
        if is_windows:
            args = ["/r", "/t", "0"] + (["/f"] if force else [])
            return (PowerAction.REBOOT.value, args)
        if is_linux:
            args = (["--force"] if force else []) + ["--no-block"]
            return (PowerAction.REBOOT.value, args)
        if is_macos:
            return (PowerAction.REBOOT.value, [])
        return (PowerAction.REBOOT.value, [])

    raise ValidationError(
        "Unsupported system power action.",
        details={"action": action.value},
    )


@dataclass(frozen=True, slots=True)
class SystemActionCommand:
    argv: list[str]
    os_name: str
    action: str


def build_system_action_command(
    action: str,
    args: list[str] | None = None,
) -> SystemActionCommand | tuple[bool, str]:
    action = str(action or "").strip()
    if not action:
        return (False, "System action is required.")
    base_args = [str(value) for value in (args or [])]
    if os.is_windows():
        os_name = "Windows"
    elif os.is_macos():
        os_name = "Darwin"
    elif os.is_linux():
        os_name = "Linux"
    else:
        os_name = "Unknown"
    cmd_map: dict[str, dict[str, list[str]]] = {
        "Windows": {
            "shutdown": ["shutdown"],
            "reboot": ["shutdown"],
            "hibernate": ["shutdown", "/h"],
        },
        "Darwin": {
            "shutdown": ["shutdown", "-h"],
            "reboot": ["shutdown", "-r"],
            "suspend": ["pmset", "sleepnow"],
        },
        "Linux": {
            "shutdown": ["systemctl", "poweroff"],
            "reboot": ["systemctl", "reboot"],
            "suspend": ["systemctl", "suspend"],
            "hibernate": ["systemctl", "hibernate"],
        },
    }
    base_command = cmd_map.get(os_name, {}).get(action)
    if not base_command:
        return (False, f"Action '{action}' not supported on {os_name}")
    command = list(base_command)
    if os_name == "Darwin":
        if action in {"shutdown", "reboot"}:
            if len(base_args) > 1:
                return (
                    False,
                    f"Action '{action}' supports at most one argument on {os_name}",
                )
            command.append(base_args[0] if base_args else "now")
        elif base_args:
            return (False, f"Action '{action}' does not accept arguments on {os_name}")
    else:
        command.extend(base_args)
    return SystemActionCommand(argv=command, os_name=os_name, action=action)


def execute_system_action(
    executor: CommandExecutorProtocol,
    action: str,
    args: list[str] | None = None,
    use_sudo: bool = False,
) -> tuple[bool, str]:
    build_result = build_system_action_command(action, args)
    if isinstance(build_result, tuple):
        return build_result
    result = executor.execute(build_result.argv, timeout=5, shell=False, use_sudo=use_sudo)
    action_name = build_result.action
    if result.return_code == 0:
        return (True, f"{action_name.title()} initiated")
    return (
        False,
        f"{action_name.title()} failed: {result.stderr.strip() or 'Unknown error'}",
    )
