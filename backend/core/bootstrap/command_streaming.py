"""SoAI - Bootstrap command streaming helpers [backend/core/bootstrap/command_streaming.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import subprocess

from core.bootstrap.install_diagnostics import InstallDiagnostics
from core.bootstrap.launch_console import emit
from core.concurrency.deadlines import MonotonicDeadline, deadline_after
from core.errors.exceptions import StateError
from core.platform.os import is_windows
from core.system.commands import run_argv_capture
from core.system.process_launcher import spawn_managed_process

__all__ = ("run_bootstrap_command",)


def run_bootstrap_command(
    command: list[str],
    *,
    log_prefix: str,
    cwd: str | None = None,
    env: dict[str, str] | None = None,
    diagnostics: InstallDiagnostics | None = None,
    deadline: MonotonicDeadline | None = None,
) -> None:
    if is_windows():

        def emit_line(line: str) -> None:
            if stripped := line.strip():
                emit("INFO", f"{log_prefix}{stripped}")

        result = run_argv_capture(
            command,
            cwd=cwd,
            env=env,
            timeout=7200,
            deadline=deadline if deadline is not None else deadline_after(7200),
            encoding="utf-8",
            errors="replace",
            on_output_line=emit_line,
        )
        if diagnostics is not None:
            diagnostics.record_command_result(log_prefix.rstrip(": "), result)
        if result.return_code != 0:
            raise subprocess.CalledProcessError(
                result.return_code, command, output=result.stdout, stderr=result.stderr
            )
        return
    if diagnostics is not None:
        diagnostics.run(command, label=log_prefix.rstrip(": "), cwd=cwd, env=env)
        return
    with spawn_managed_process(
        command,
        cwd=cwd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    ) as process:
        try:
            if process.stdout is None:
                raise StateError("Subprocess stdout pipe is unavailable.")
            for line in process.stdout:
                if isinstance(line, bytes):
                    stripped = line.decode("utf-8", errors="replace").strip()
                else:
                    stripped = line.strip()
                if stripped:
                    emit("INFO", f"{log_prefix}{stripped}")
            exit_code = process.wait()
        except KeyboardInterrupt:
            process.kill()
            raise
    if exit_code != 0:
        raise subprocess.CalledProcessError(exit_code, command)
