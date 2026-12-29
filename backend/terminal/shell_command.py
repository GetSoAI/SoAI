"""SoAI - Terminal shell command resolution [backend/terminal/shell_command.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import io
import shlex
import shutil
import sys
from dataclasses import dataclass

from core.errors.exceptions import StateError, ValidationError

__all__ = (
    "PTYShellCommand",
    "resolve_shell_command",
)


@dataclass(frozen=True, slots=True)
class PTYShellCommand:
    original: str
    executable_path: str
    argv: tuple[str, ...]
    command_line_arguments: str


def resolve_shell_command(shell: str, *, user_specified: bool) -> PTYShellCommand:
    try:
        executable_token, command_line_arguments = _split_executable_token(shell)
        argument_values = _split_exec_arguments(command_line_arguments)
    except ValidationError as exception:
        if user_specified:
            raise
        raise StateError(f"Default shell is invalid: {shell}") from exception
    executable_name = _strip_matching_quotes(executable_token)
    executable_path = shutil.which(executable_name)
    if executable_path is None:
        if user_specified:
            raise ValidationError(f"Shell not found: {executable_name}")
        raise StateError(f"Default shell not found: {executable_name}")
    return PTYShellCommand(
        original=shell,
        executable_path=executable_path,
        argv=tuple([executable_path, *argument_values]),
        command_line_arguments=command_line_arguments,
    )


def _split_executable_token(shell: str) -> tuple[str, str]:
    shell_stream = io.StringIO(shell)
    lexer = shlex.shlex(shell_stream, posix=sys.platform != "win32")
    lexer.whitespace_split = True
    lexer.commenters = ""
    try:
        executable_token = lexer.get_token()
    except ValueError as exception:
        raise ValidationError(f"Shell command is invalid: {exception}") from exception
    if not executable_token:
        raise ValidationError("Shell command must not be empty.")
    return executable_token, shell_stream.read().strip()


def _split_exec_arguments(command_line_arguments: str) -> list[str]:
    if sys.platform == "win32":
        return []
    try:
        return shlex.split(command_line_arguments)
    except ValueError as exception:
        raise ValidationError(f"Shell command is invalid: {exception}") from exception


def _strip_matching_quotes(value: str) -> str:
    if len(value) < 2:
        return value
    first_char = value[0]
    if first_char not in {'"', "'"}:
        return value
    if value[-1] != first_char:
        return value
    return value[1:-1]
