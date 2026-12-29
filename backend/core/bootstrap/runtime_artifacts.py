"""SoAI - Runtime artifact bootstrap orchestration [backend/core/bootstrap/runtime_artifacts.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
import platform
import subprocess
from collections.abc import Callable

from core.bootstrap.ffmpeg_installation import ensure_windows_ffmpeg_runtime
from core.bootstrap.ffmpeg_runtime import windows_ffmpeg_installation_directory
from core.bootstrap.install_diagnostics import InstallDiagnostics
from core.bootstrap.java_runtime import (
    ensure_java_runtime_installed,
    is_java_runtime_installed,
    java_runtime_installation_directory,
)
from core.bootstrap.launch_console import emit
from core.bootstrap.launcher_config import is_offline_mode_enabled
from core.bootstrap.playwright_browser_state import is_expected_chromium_installed
from core.bootstrap.runtime_directories import (
    PLAYWRIGHT_BROWSERS_PATH_ENV,
    SOAI_STATE_DIR_ENV,
    TIKTOKEN_CACHE_DIR_ENV,
    ensure_runtime_directory_environment,
    resolve_runtime_directory_path,
)
from core.bootstrap.tika_server_jar import (
    ensure_tika_server_jar_installed,
    has_verified_packaged_tika_distribution,
    is_tika_server_jar_installed,
    tika_runtime_installation_directory,
)
from core.bootstrap.tiktoken_cache import (
    ensure_tiktoken_cache_installed,
    find_invalid_tiktoken_cache_assets,
)
from core.browser.playwright_installation import install_chromium
from core.errors.exceptions import SoAIError, StateError
from core.meta.paths import join_data_abs
from core.system.commands import CommandResult

__all__ = ("ensure_runtime_artifacts_if_needed", "runtime_artifact_preservation_directories")


_CHROMIUM_INSTALL_TIMEOUT_SEC = 7200


def ensure_runtime_artifacts_if_needed(
    repo_root_path: str,
    *,
    python_executable: str,
    diagnostics: InstallDiagnostics | None = None,
    retain_backup_for: Callable[[str], bool] | None = None,
    validate_retained_runtime_directory: Callable[[str, str], None] | None = None,
) -> None:
    if platform.system() == "Windows":
        try:
            ensure_windows_ffmpeg_runtime(
                repo_root_path,
                retain_backup_for=retain_backup_for,
                validate_retained_directory=validate_retained_runtime_directory,
            )
        except (SoAIError, OSError, ValueError, subprocess.SubprocessError) as exception:
            if diagnostics is not None:
                diagnostics.record_probe(
                    "managed FFmpeg",
                    CommandResult(return_code=1, stdout="", stderr=str(exception)),
                    terminal=True,
                )
            raise
    runtime_directories = ensure_runtime_directory_environment(repo_root_path)
    browsers_path = runtime_directories.playwright_browsers_path
    needs_playwright = not is_expected_chromium_installed(browsers_path=browsers_path)
    needs_java = not is_java_runtime_installed(repo_root_path)
    needs_tika_jar = not is_tika_server_jar_installed(repo_root_path)
    needs_tiktoken = bool(
        find_invalid_tiktoken_cache_assets(runtime_directories.tiktoken_cache_path),
    )
    if not needs_playwright and not needs_java and not needs_tika_jar and not needs_tiktoken:
        return
    if is_offline_mode_enabled(repo_root_path):
        missing: list[str] = []
        if needs_playwright:
            missing.append("Playwright Chromium")
        if needs_java:
            missing.append("managed Java runtime (for Tika)")
        if needs_tika_jar and not has_verified_packaged_tika_distribution(repo_root_path):
            missing.append("Apache Tika server jar")
        if needs_tiktoken:
            missing.append("tiktoken encoding cache")
        if missing:
            missing_text = ", ".join(missing)
            raise StateError(
                f"SYSTEM.RUNTIME.STAY_OFFLINE is enabled but required runtime artifacts are missing or out of date: {missing_text}. Run once online to bootstrap, or disable SYSTEM.RUNTIME.STAY_OFFLINE in config.yaml.",
            )
    check = "runtime artifacts"
    try:
        if needs_playwright:
            check = "Playwright Chromium"
            emit("INFO", "Installing Playwright Chromium runtime artifact...")
            install_chromium(
                python_executable=python_executable,
                repo_root_path=repo_root_path,
                browsers_path=browsers_path,
                timeout_sec=_CHROMIUM_INSTALL_TIMEOUT_SEC,
                diagnostics=diagnostics,
            )
        if needs_java:
            check = "managed Java runtime"
            emit("INFO", "Installing managed Java runtime artifact...")
            ensure_java_runtime_installed(
                repo_root_path,
                retain_backup_for=retain_backup_for,
                validate_retained_directory=validate_retained_runtime_directory,
            )
        if needs_tika_jar:
            check = "Apache Tika server jar"
            emit(
                "INFO",
                "Installing Apache Tika server runtime artifact. Please wait; this can take several minutes.",
            )
            ensure_tika_server_jar_installed(
                repo_root_path,
                retain_backup_for=retain_backup_for,
                validate_retained_directory=validate_retained_runtime_directory,
            )
        if needs_tiktoken:
            check = "tiktoken encoding cache"
            emit("INFO", "Installing managed tiktoken encoding cache...")
            ensure_tiktoken_cache_installed(
                repo_root_path,
                runtime_directories.tiktoken_cache_path,
                runtime_directories.locks_path,
            )
    except (SoAIError, OSError, ValueError, subprocess.SubprocessError) as exception:
        if diagnostics is not None:
            diagnostics.record_probe(
                check,
                CommandResult(return_code=1, stdout="", stderr=str(exception)),
                terminal=True,
            )
        raise


def runtime_artifact_preservation_directories(repo_root_path: str) -> tuple[str, ...]:
    state = resolve_runtime_directory_path(
        repo_root_path, SOAI_STATE_DIR_ENV, join_data_abs(repo_root_path, "state")
    )
    return (
        java_runtime_installation_directory(repo_root_path),
        tika_runtime_installation_directory(repo_root_path),
        windows_ffmpeg_installation_directory(repo_root_path),
        resolve_runtime_directory_path(
            repo_root_path,
            PLAYWRIGHT_BROWSERS_PATH_ENV,
            os.path.join(state, "playwright-browsers"),
            zero_means_unset=True,
        ),
        resolve_runtime_directory_path(
            repo_root_path,
            TIKTOKEN_CACHE_DIR_ENV,
            os.path.join(state, "tiktoken-cache"),
        ),
    )
