"""SoAI - Host command capture and result validation [backend/core/system/commands.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import codecs
import locale
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from contextlib import ExitStack
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, TypedDict

from core.concurrency.deadlines import MonotonicDeadline, deadline_after, earliest_deadline
from core.errors.exceptions import ProcessError, ProcessGroupCleanupError, ValidationError
from core.platform.os import is_windows
from core.system.bounded_stream_capture import SynchronousCommandStreams
from core.system.protocols import (
    CommandResultProtocol,
    StartupInfoProtocol,
)
from core.system.subprocess_platform import (
    WINDOWS_CREATE_BREAKAWAY_FROM_JOB,
    WINDOWS_CREATE_SUSPENDED,
    resolve_subprocess_creationflags,
    resolve_subprocess_environment,
    resolve_subprocess_paths,
    resolve_subprocess_startupinfo,
    windows_no_window_creationflags,
)
from core.system.windows_process_jobs import WindowsProcessJob
from core.validation.strict_integer import is_strict_int

__all__ = (
    "CommandResult",
    "require_command_result",
    "ProcessInfo",
    "run_argv_capture",
)

if TYPE_CHECKING:
    from typing import Literal

    from core.concurrency.protocols import CancellationTokenProtocol

    type CommandStartupFailure = Literal["not_found", "permission_denied", "unavailable"]


class _CaptureOptions(TypedDict):
    executable: str | None
    cwd: str | None
    env: Mapping[str, str] | None
    startupinfo: StartupInfoProtocol | None
    creationflags: int
    encoding: str | None
    errors: str | None


class ProcessInfo(TypedDict):
    pid: int
    name: str
    username: str | None
    cpu_percent: float
    memory_mb: float
    create_time: float


@dataclass(frozen=True, slots=True)
class CommandResult:
    stdout: str
    return_code: int
    stderr: str
    timed_out: bool | None = field(default=None, compare=False)
    startup_failure: CommandStartupFailure | None = field(default=None, compare=False)


def run_argv_capture(
    argv: Sequence[str],
    *,
    timeout: float,
    stdin_text: str | None = None,
    env: Mapping[str, str] | None = None,
    cwd: str | None = None,
    encoding: str | None = None,
    errors: str | None = None,
    startupinfo: StartupInfoProtocol | None = None,
    creationflags: int | None = None,
    check: bool = False,
    deadline: MonotonicDeadline | None = None,
    cancellation_token: CancellationTokenProtocol | None = None,
    on_output_line: Callable[[str], None] | None = None,
) -> CommandResult:
    argv_list = [str(part) for part in argv]
    if on_output_line is not None and not is_windows():
        raise ValidationError("Synchronous live output requires Windows owned capture.")
    try:
        process_paths = resolve_subprocess_paths(argv_list, cwd)
        options: _CaptureOptions = {
            "executable": process_paths.executable,
            "cwd": process_paths.working_directory,
            "env": resolve_subprocess_environment(env),
            "startupinfo": resolve_subprocess_startupinfo(startupinfo),
            "creationflags": (
                resolve_subprocess_creationflags(creationflags)
                if creationflags is not None
                else windows_no_window_creationflags()
            ),
            "encoding": encoding,
            "errors": errors,
        }
        if (
            not is_windows()
            and deadline is None
            and cancellation_token is None
            and on_output_line is None
        ):
            process = subprocess.run(
                argv_list,
                shell=False,
                capture_output=True,
                text=True,
                input=stdin_text,
                timeout=timeout,
                check=False,
                **options,
            )
        else:
            capture_deadline = deadline_after(timeout)
            capture_deadline = earliest_deadline(deadline, capture_deadline) or capture_deadline
            process = _capture_owned_command(
                argv_list, options, stdin_text, capture_deadline, cancellation_token, on_output_line
            )
        result = CommandResult(
            stdout=process.stdout,
            return_code=process.returncode,
            stderr=process.stderr,
            timed_out=False,
        )
    except subprocess.TimeoutExpired as exception:
        output_encoding = _command_output_encoding(encoding)
        result = CommandResult(
            stdout=_decode_timeout_output(exception.stdout, output_encoding, errors),
            return_code=124,
            stderr=_decode_timeout_output(exception.stderr, output_encoding, errors)
            or f"Timeout after {timeout}s",
            timed_out=True,
        )
    except FileNotFoundError as exception:
        result = CommandResult(
            stdout="",
            return_code=127,
            stderr=f"Command not found: {exception!s}",
            timed_out=False,
            startup_failure="not_found",
        )
    except OSError as exception:
        result = CommandResult(
            stdout="",
            return_code=127,
            stderr=f"Command could not start: {exception!s}",
            timed_out=False,
            startup_failure=(
                "permission_denied" if isinstance(exception, PermissionError) else "unavailable"
            ),
        )
    if check and result.return_code != 0:
        failure = subprocess.CalledProcessError(
            result.return_code,
            argv_list,
            output=result.stdout,
            stderr=result.stderr,
        )
        if result.timed_out:
            failure.add_note(f"SoAI command capture exceeded its {timeout}s deadline.")
        raise failure
    return result


def _capture_owned_command(
    arguments: list[str],
    options: _CaptureOptions,
    stdin_text: str | None,
    deadline: MonotonicDeadline,
    cancellation_token: CancellationTokenProtocol | None,
    on_output_line: Callable[[str], None] | None = None,
) -> subprocess.CompletedProcess[str]:
    if is_windows():
        return _capture_windows_command(
            arguments, options, stdin_text, deadline, cancellation_token, on_output_line
        )

    def remaining_time() -> float:
        if cancellation_token is not None:
            cancellation_token.raise_if_cancelled()
        remaining = deadline.remaining_seconds()
        if remaining <= 0:
            raise subprocess.TimeoutExpired(arguments, 0)
        return remaining

    remaining_time()
    with subprocess.Popen(
        arguments,
        shell=False,
        stdin=None if stdin_text is None else subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        **options,
    ) as child:
        try:
            remaining = remaining_time()
            stdout, stderr = child.communicate(stdin_text, timeout=remaining)
            return subprocess.CompletedProcess(arguments, child.wait(), stdout, stderr)
        finally:
            if child.returncode is None:
                child.kill()


def _capture_windows_command(
    arguments: list[str],
    options: _CaptureOptions,
    stdin_text: str | None,
    deadline: MonotonicDeadline,
    cancellation_token: CancellationTokenProtocol | None,
    on_output_line: Callable[[str], None] | None = None,
) -> subprocess.CompletedProcess[str]:
    if deadline.expired():
        raise subprocess.TimeoutExpired(arguments, 0)
    if cancellation_token is not None:
        cancellation_token.raise_if_cancelled()
    if options["creationflags"] & WINDOWS_CREATE_BREAKAWAY_FROM_JOB:
        raise ValidationError("Finite Windows capture cannot allow process-tree breakaway.")
    encoding = _command_output_encoding(options["encoding"])
    errors = options["errors"] or "strict"
    codecs.lookup(encoding)
    codecs.lookup_error(errors)
    ordinary_deadline = MonotonicDeadline(
        deadline.deadline_monotonic - min(5.0, deadline.remaining_seconds() / 10)
    )
    binary_options: _CaptureOptions = {**options, "encoding": None, "errors": None}
    binary_options["creationflags"] |= WINDOWS_CREATE_SUSPENDED
    with ExitStack() as resources:
        job = resources.enter_context(WindowsProcessJob())
        child = resources.enter_context(
            subprocess.Popen[bytes](
                arguments,
                shell=False,
                stdin=None if stdin_text is None else subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=False,
                bufsize=0,
                **binary_options,
            )
        )
        streams: SynchronousCommandStreams | None = None
        try:
            streams = SynchronousCommandStreams(
                stdout=child.stdout,
                stderr=child.stderr,
                stdin=child.stdin,
                input_bytes=None if stdin_text is None else stdin_text.encode(encoding, errors),
                maximum_bytes=4 * 1024 * 1024 if on_output_line is not None else None,
                on_output_line=on_output_line,
                encoding=encoding,
                errors=errors,
            )
            job.admit_suspended_process(child, ordinary_deadline)
            streams.start()
            timed_out = not job.wait_for_exit(
                ordinary_deadline, cancellation_token, streams.raise_if_failed
            )
        except OSError as exception:
            raise ProcessError(
                "Finite Windows command execution failed.", cause=exception
            ) from exception
        finally:
            try:
                if child.poll() is None:
                    child.kill()
                job.terminate_and_wait(deadline)
                return_code = child.wait(timeout=deadline.remaining_seconds())
                if streams is not None:
                    streams.join(deadline)
            except (OSError, ProcessError, subprocess.SubprocessError) as exception:
                retained = resources.pop_all()
                failure = ProcessGroupCleanupError(
                    "Finite Windows command cleanup remains unverified.",
                    process=child,
                    cause=exception,
                )

                async def finish_cleanup() -> None:
                    def finish_retained() -> None:
                        cleanup_deadline = deadline_after(5)
                        if child.poll() is None:
                            child.kill()
                        job.terminate_and_wait(cleanup_deadline)
                        child.wait(timeout=cleanup_deadline.remaining_seconds())
                        if streams is not None:
                            streams.join(cleanup_deadline)
                        retained.close()

                    await asyncio.to_thread(finish_retained)

                failure.owned_cleanup_callbacks.append(finish_cleanup)
                raise failure from exception
        if streams is None:
            raise ProcessError("Finite Windows capture has no owned streams.")
        streams.raise_if_failed()
        stdout = (
            streams.stdout.diagnostic(encoding, errors).replace("\r\n", "\n").replace("\r", "\n")
        )
        stderr = (
            streams.stderr.diagnostic(encoding, errors).replace("\r\n", "\n").replace("\r", "\n")
        )
        if timed_out:
            raise subprocess.TimeoutExpired(arguments, 0, output=stdout, stderr=stderr)
        return subprocess.CompletedProcess(arguments, return_code, stdout, stderr)


def _command_output_encoding(encoding: str | None) -> str:
    if encoding == "locale" or (encoding is None and not sys.flags.utf8_mode):
        return locale.getencoding()
    return encoding or "utf-8"


def _decode_timeout_output(value: str | bytes | None, encoding: str, errors: str | None) -> str:
    if value is None:
        return ""
    decoded = (
        codecs.getincrementaldecoder(encoding)(errors or "strict").decode(value)
        if isinstance(value, bytes)
        else value
    )
    return decoded.replace("\r\n", "\n").replace("\r", "\n")


def require_command_result(result: CommandResultProtocol, *, error_message: str) -> None:
    if (
        not is_strict_int(result.return_code)
        or not isinstance(result.stdout, str)
        or not isinstance(result.stderr, str)
    ):
        raise ValidationError(error_message)
