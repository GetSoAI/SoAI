"""SoAI - Cancellable media subprocess execution [backend/core/media/process_runtime.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import os
from typing import TYPE_CHECKING

from core.bootstrap.ffmpeg_runtime import managed_windows_media_executable
from core.bootstrap.venv_paths import get_venv_path
from core.errors.exceptions import (
    PayloadTooLargeError,
    ProcessError,
    ServiceUnavailableError,
    SoAITimeoutError,
    StateError,
)
from core.errors.payload import ErrorPublicPayload
from core.errors.public_projection import apply_public_error_payload
from core.meta.paths import get_repo_root
from core.state.state_names import PLUGIN_STATE_BACKEND_NOT_INSTALLED, PLUGIN_STATE_PERSISTENT_READY
from core.system.async_process_capture import run_argv_capture_async, run_argv_capture_bytes_async

if TYPE_CHECKING:
    from collections.abc import Sequence

    from core.bootstrap.ffmpeg_runtime import MediaExecutableName
    from core.concurrency.bounded_blocking import BoundedBlockingPool
    from core.concurrency.deadlines import MonotonicDeadline
    from core.state.state_names import PluginStateName
    from core.system.async_process_capture import BinaryCommandResult
    from core.system.commands import CommandResult
    from core.types.json import JSONDict

__all__ = (
    "MediaProcessError",
    "capture_video_descriptor_metadata",
    "build_managed_media_dependency_unavailable_error",
    "build_media_process_error",
    "ffmpeg_available",
    "read_built_in_speech_runtime_status",
    "probe_media_encoders",
    "resolve_managed_media_executable",
    "resolve_managed_media_executables",
    "media_process_base_argv",
    "require_media_process_success",
    "run_media_process",
)

_MAX_METADATA_BYTES = 1_048_576
_MAX_DIAGNOSTIC_BYTES = 4096
_FFMPEG_EXECUTABLE = "ffmpeg"


class MediaProcessError(ProcessError): ...


def build_media_process_error(
    message: str, *, details: JSONDict | None = None
) -> MediaProcessError:
    error = MediaProcessError(message, details=details)
    apply_public_error_payload(error, ErrorPublicPayload(code=error.code, message=message))
    return error


def media_process_base_argv(executable: str = _FFMPEG_EXECUTABLE) -> list[str]:
    return [executable, "-nostdin", "-hide_banner", "-loglevel", "error", "-y"]


def _media_dependency_error(dependency: str, message: str) -> ServiceUnavailableError:
    error = ServiceUnavailableError(message)
    apply_public_error_payload(
        error,
        ErrorPublicPayload(
            code="media_dependency_unavailable",
            message=message,
            details={"dependency": dependency},
            http_status=503,
        ),
    )
    return error


def build_managed_media_dependency_unavailable_error(
    program: MediaExecutableName,
) -> ServiceUnavailableError:
    return _media_dependency_error(
        program, f"Managed {program} is unavailable. Repair the SoAI runtime."
    )


def _managed_media_executable(program: MediaExecutableName) -> str:
    repo_root = get_repo_root()
    if os.name == "nt":
        return managed_windows_media_executable(repo_root, program)
    runtime_bin = os.path.join(get_venv_path(repo_root), "bin")
    executable = os.path.join(runtime_bin, program)
    if not os.path.isfile(executable) or not os.access(executable, os.X_OK):
        raise StateError(
            "The managed media executable is missing or cannot be executed.",
            details={"path": executable},
        )
    return executable


async def resolve_managed_media_executable(
    program: MediaExecutableName, *, deadline: MonotonicDeadline | None = None
) -> str:
    try:
        async with asyncio.timeout_at(None if deadline is None else deadline.deadline_monotonic):
            return await asyncio.to_thread(_managed_media_executable, program)
    except TimeoutError as exception:
        raise SoAITimeoutError(f"Managed {program} lookup timed out.") from exception
    except (OSError, StateError, ValueError) as exception:
        raise build_managed_media_dependency_unavailable_error(program) from exception


async def resolve_managed_media_executables(
    *, deadline: MonotonicDeadline | None = None
) -> tuple[str, str]:
    return (
        await resolve_managed_media_executable("ffmpeg", deadline=deadline),
        await resolve_managed_media_executable("ffprobe", deadline=deadline),
    )


async def read_built_in_speech_runtime_status() -> PluginStateName:
    if await ffmpeg_available():
        return PLUGIN_STATE_PERSISTENT_READY
    return PLUGIN_STATE_BACKEND_NOT_INSTALLED


async def ffmpeg_available() -> bool:
    try:
        await resolve_managed_media_executable("ffmpeg")
    except ServiceUnavailableError:
        return False
    return True


async def capture_video_descriptor_metadata(
    descriptor: int,
    *,
    executable: str,
    entries: str,
    deadline: MonotonicDeadline,
    pool: BoundedBlockingPool | None,
    count_packets: bool = True,
) -> bytes:
    result = await run_argv_capture_bytes_async(
        (
            executable,
            "-v",
            "error",
            "-protocol_whitelist",
            "fd",
            "-of",
            "json",
            *(("-count_packets",) if count_packets else ()),
            "-show_entries",
            entries,
            "fd:",
        ),
        stdin_descriptor=descriptor,
        deadline=deadline,
        preparation_pool=pool,
        max_stdout_bytes=_MAX_METADATA_BYTES,
        stderr_tail_bytes=_MAX_DIAGNOSTIC_BYTES,
    )
    require_media_process_success(result, dependency_name="ffprobe", operation_name="Video probing")
    if result.stderr.strip():
        raise build_media_process_error("The video could not be read completely.")
    return result.stdout


async def probe_media_encoders(
    executable: str, pool: BoundedBlockingPool | None, deadline: MonotonicDeadline
) -> frozenset[str]:
    capability = await run_argv_capture_bytes_async(
        (executable, "-hide_banner", "-encoders"),
        deadline=deadline,
        preparation_pool=pool,
        max_stdout_bytes=1_048_576,
        stderr_tail_bytes=4096,
    )
    require_media_process_success(
        capability, dependency_name="ffmpeg", operation_name="Media encoder availability"
    )
    return frozenset(
        fields[1].decode("ascii")
        for line in capability.stdout.splitlines()
        if len(fields := line.split()) >= 2
        and len(fields[0]) == 6
        and fields[0].startswith((b"V", b"A"))
        and fields[1].isascii()
        and fields[1] != b"="
    )


async def run_media_process(
    argv: Sequence[str],
    *,
    timeout_seconds: float,
    dependency_name: str,
    operation_name: str,
    capture_stdout: bool,
    require_empty_stderr: bool = False,
    retain_process_until_exit: bool = False,
    deadline: MonotonicDeadline | None = None,
    stdin_descriptor: int | None = None,
    pool: BoundedBlockingPool | None = None,
) -> str:
    if argv and argv[0] == "ffmpeg":
        argv = (await resolve_managed_media_executable("ffmpeg", deadline=deadline), *argv[1:])
    elif argv and argv[0] == "ffprobe":
        argv = (await resolve_managed_media_executable("ffprobe", deadline=deadline), *argv[1:])
    try:
        if stdin_descriptor is None:
            result: CommandResult | BinaryCommandResult = await run_argv_capture_async(
                argv,
                timeout=timeout_seconds,
                max_stdout_bytes=_MAX_METADATA_BYTES,
                stderr_tail_bytes=_MAX_DIAGNOSTIC_BYTES,
                retain_process_until_exit=retain_process_until_exit,
                deadline=deadline,
            )
        else:
            result = await run_argv_capture_bytes_async(
                argv,
                stdin_descriptor=stdin_descriptor,
                timeout=timeout_seconds,
                deadline=deadline,
                preparation_pool=pool,
                max_stdout_bytes=_MAX_METADATA_BYTES,
                stderr_tail_bytes=_MAX_DIAGNOSTIC_BYTES,
            )
    except PayloadTooLargeError as exception:
        if capture_stdout:
            raise
        raise build_media_process_error(
            f"{operation_name} produced too much output."
        ) from exception
    except (OSError, ProcessError) as exception:
        raise build_media_process_error(f"{operation_name} could not finish safely.") from exception
    require_media_process_success(
        result, dependency_name=dependency_name, operation_name=operation_name
    )
    if require_empty_stderr and result.stderr.strip():
        raise build_media_process_error(
            f"{operation_name} could not inspect the source completely."
        )
    if not capture_stdout:
        return ""
    return (
        result.stdout.decode(errors="replace")
        if isinstance(result.stdout, bytes)
        else result.stdout
    )


def require_media_process_success(
    result: CommandResult | BinaryCommandResult,
    *,
    dependency_name: str,
    operation_name: str,
) -> None:
    if result.startup_failure is not None:
        message = f"Media processing requires {dependency_name}. Install FFmpeg and try again."
        if result.startup_failure == "permission_denied":
            message = f"Could not run {dependency_name}. Check FFmpeg executable permissions."
        elif result.startup_failure == "unavailable":
            message = f"Could not start {dependency_name}. Check or repair the FFmpeg installation."
        raise _media_dependency_error(dependency_name, message)
    if result.timed_out:
        raise SoAITimeoutError(f"{operation_name} timed out.")
    if result.return_code != 0:
        raise build_media_process_error(
            f"{operation_name} failed. Check that the media file is readable and supported.",
            details={"return_code": result.return_code},
        )
