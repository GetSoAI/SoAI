"""SoAI - Managed FFmpeg runtime for Windows [backend/core/bootstrap/ffmpeg_runtime.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
from functools import cache
from typing import TYPE_CHECKING, Literal

from core.errors.exceptions import StateError
from core.meta.paths import join_data_abs
from core.system.native_runtime_probes import capture_native_probe, native_probe_budget
from core.timing.constants import INTERACTIVE_TIMEOUT_SEC

if TYPE_CHECKING:
    from core.system.native_runtime_probes import NativeProbeBudget

    type MediaExecutableName = Literal["ffmpeg", "ffprobe"]

__all__ = (
    "FFMPEG_WINDOWS_VERSION",
    "managed_windows_media_executable",
    "verify_windows_ffmpeg_runtime",
    "windows_ffmpeg_archive_directory",
    "windows_ffmpeg_archive_name",
    "windows_ffmpeg_installation_directory",
)

FFMPEG_WINDOWS_VERSION = "9.1"


def windows_ffmpeg_archive_directory() -> str:
    return f"ffmpeg-{FFMPEG_WINDOWS_VERSION}-win64-lgpl-shared"


def windows_ffmpeg_archive_name() -> str:
    return f"{windows_ffmpeg_archive_directory()}.zip"


def windows_ffmpeg_installation_directory(repo_root_path: str) -> str:
    return join_data_abs(repo_root_path, "state", "ffmpeg", FFMPEG_WINDOWS_VERSION)


def _binary_directory(directory: str) -> str:
    return os.path.join(directory, "runtime", windows_ffmpeg_archive_directory(), "bin")


def _verify_executable(
    binary_directory: str, program: MediaExecutableName, budget: NativeProbeBudget
) -> str:
    executable = os.path.join(binary_directory, f"{program}.exe")
    subject = "Managed FFmpeg" if program == "ffmpeg" else "Managed FFprobe"
    result = capture_native_probe((executable, "-version"), budget=budget, subject=subject)
    if result.return_code != 0 or result.stdout.split(maxsplit=3)[:3] != [
        program,
        "version",
        FFMPEG_WINDOWS_VERSION,
    ]:
        raise StateError(
            f"{subject} executable or its libraries failed verification.",
            details={"return_code": result.return_code, "stderr": result.stderr},
        )
    return executable


@cache
def managed_windows_media_executable(repo_root_path: str, program: MediaExecutableName) -> str:
    binary_directory = _binary_directory(windows_ffmpeg_installation_directory(repo_root_path))
    budget = native_probe_budget(INTERACTIVE_TIMEOUT_SEC, roots=(binary_directory,))
    return _verify_executable(binary_directory, program, budget)


def verify_windows_ffmpeg_runtime(directory: str) -> None:
    binary_directory = _binary_directory(directory)
    budget = native_probe_budget(INTERACTIVE_TIMEOUT_SEC, roots=(binary_directory,), probe_count=2)
    _verify_executable(binary_directory, "ffmpeg", budget)
    _verify_executable(binary_directory, "ffprobe", budget)
