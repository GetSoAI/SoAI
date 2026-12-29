"""SoAI - MCP shell command lines per host shell [backend/mcp/tools/shell_command_lines.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import base64
import shlex

from core.runtime.platform import get_runtime_platform
from core.terminal.default_shell import get_default_shell

__all__ = (
    "build_interactive_shell",
    "build_non_tty_shell_command",
    "build_workdir_change_line",
    "encode_shell_input_text",
    "resolve_default_shell_executable",
)

POSIX_DEFAULT_SHELL = "bash"
POSIX_LOGIN_SHELL_NAMES: frozenset[str] = frozenset({"bash", "zsh"})
WINDOWS_COMMAND_INTERPRETER_NAMES: frozenset[str] = frozenset({"cmd", "cmd.exe"})
WINDOWS_POWERSHELL_NAMES: frozenset[str] = frozenset(
    {"powershell", "powershell.exe", "pwsh", "pwsh.exe"}
)


def resolve_default_shell_executable() -> str:
    if not get_runtime_platform().is_windows:
        return POSIX_DEFAULT_SHELL
    default_shell = get_default_shell()
    if any(character.isspace() for character in default_shell):
        return f'"{default_shell}"'
    return default_shell


def build_non_tty_shell_command(
    *,
    shell_exe: str,
    login: bool,
    workdir: str,
    cmd: str,
) -> str:
    normalized_shell = shell_exe.strip() or resolve_default_shell_executable()
    shell_name = _shell_name(normalized_shell)
    if get_runtime_platform().is_windows:
        if shell_name in WINDOWS_COMMAND_INTERPRETER_NAMES:
            return f'{normalized_shell} /d /s /c "cd /d "{workdir}" && {cmd}"'
        if shell_name in WINDOWS_POWERSHELL_NAMES:
            script = f"{_powershell_workdir_change(workdir)}\n{cmd}"
            encoded_script = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
            profile_option = "" if login else " -NoProfile"
            return f"{normalized_shell} -NoLogo{profile_option} -EncodedCommand {encoded_script}"
    command_to_run = f"cd {shlex.quote(workdir)} && {cmd}"
    if shell_name in POSIX_LOGIN_SHELL_NAMES:
        return f"{normalized_shell} {'-lc' if login else '-c'} {shlex.quote(command_to_run)}"
    return f"{normalized_shell} -c {shlex.quote(command_to_run)}"


def build_interactive_shell(*, shell_exe: str, login: bool) -> str | None:
    normalized_shell = shell_exe.strip() if shell_exe else ""
    if not normalized_shell:
        return None
    if login and _shell_name(normalized_shell) in POSIX_LOGIN_SHELL_NAMES:
        return f"{normalized_shell} -l"
    return normalized_shell


def build_workdir_change_line(*, shell_exe: str, workdir: str) -> str:
    shell_name = _shell_name(shell_exe.strip())
    if get_runtime_platform().is_windows:
        if shell_name in WINDOWS_COMMAND_INTERPRETER_NAMES:
            return f'cd /d "{workdir}"'
        if shell_name in WINDOWS_POWERSHELL_NAMES:
            return _powershell_workdir_change(workdir)
    return f"cd {shlex.quote(workdir)}"


def encode_shell_input_text(text: str) -> bytes:
    if get_runtime_platform().is_windows:
        return text.replace("\r\n", "\r").replace("\n", "\r").encode("utf-8", errors="replace")
    return text.encode("utf-8", errors="replace")


def _shell_name(shell_exe: str) -> str:
    return shell_exe.strip('"').replace("\\", "/").rsplit("/", 1)[-1].lower()


def _powershell_workdir_change(workdir: str) -> str:
    escaped_workdir = workdir.replace("'", "''")
    return f"Set-Location -LiteralPath '{escaped_workdir}'"
