"""SoAI - Managed bootstrap runtime directory environment [backend/core/bootstrap/runtime_directories.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
from collections.abc import Generator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass

from core.bootstrap.upstream_telemetry_environment import apply_upstream_telemetry_opt_outs
from core.errors.exceptions import StateError
from core.files.windows_managed_path_handles import create_retained_windows_directories
from core.filesystem.local_file_trust import retain_trusted_local_path
from core.meta.paths import join_data_abs
from core.platform.os import is_windows
from core.system.subprocess_platform import resolve_windows_process_path

__all__ = (
    "LOCKS_PATH_ENV",
    "LAUNCHER_RUNTIME_LOCK_DIR_ENV",
    "resolve_startup_reservation_path",
    "resolve_inherited_startup_reservation",
    "PIP_CACHE_DIR_ENV",
    "PLAYWRIGHT_BROWSERS_PATH_ENV",
    "SOAI_STATE_DIR_ENV",
    "SOAI_TMP_DIR_ENV",
    "TIKTOKEN_CACHE_DIR_ENV",
    "TEMP_ENV",
    "TMPDIR_ENV",
    "TMP_ENV",
    "RuntimeDirectoryEnvironment",
    "preserve_runtime_directory_environment",
    "ensure_runtime_directory_environment",
    "resolve_runtime_directory_path",
)

LAUNCHER_RUNTIME_LOCK_DIR_ENV = "SOAI_LAUNCHER_RUNTIME_LOCK_DIR"
SOAI_STATE_DIR_ENV = "SOAI_STATE_DIR"
LOCKS_PATH_ENV = "SOAI_LOCKS_PATH"
PLAYWRIGHT_BROWSERS_PATH_ENV = "PLAYWRIGHT_BROWSERS_PATH"
SOAI_TMP_DIR_ENV = "SOAI_TMP_DIR"
TMPDIR_ENV = "TMPDIR"
TEMP_ENV = "TEMP"
TMP_ENV = "TMP"
PIP_CACHE_DIR_ENV = "PIP_CACHE_DIR"
TIKTOKEN_CACHE_DIR_ENV = "TIKTOKEN_CACHE_DIR"


@dataclass(frozen=True, slots=True)
class RuntimeDirectoryEnvironment:
    state_path: str
    locks_path: str
    playwright_browsers_path: str
    temp_path: str
    pip_cache_path: str
    tiktoken_cache_path: str


def ensure_runtime_directory_environment(
    repo_root_path: str, *, protected_paths: ExitStack | None = None
) -> RuntimeDirectoryEnvironment:
    repo_root = os.path.abspath(repo_root_path)
    state_path = _resolve_directory(
        repo_root,
        SOAI_STATE_DIR_ENV,
        join_data_abs(repo_root, "state"),
        protected_paths=protected_paths,
    )
    locks_path = _resolve_directory(
        repo_root,
        LOCKS_PATH_ENV,
        join_data_abs(repo_root, "state", "locks"),
        protected_paths=protected_paths,
    )
    playwright_browsers_path = _resolve_directory(
        repo_root,
        PLAYWRIGHT_BROWSERS_PATH_ENV,
        os.path.join(state_path, "playwright-browsers"),
        protected_paths=protected_paths,
        zero_means_unset=True,
    )
    temp_path = _resolve_directory(
        repo_root,
        SOAI_TMP_DIR_ENV,
        os.path.join(state_path, "tmp"),
        protected_paths=protected_paths,
    )
    pip_cache_path = _resolve_directory(
        repo_root,
        PIP_CACHE_DIR_ENV,
        os.path.join(state_path, "pip-cache"),
        protected_paths=protected_paths,
    )
    tiktoken_cache_path = _resolve_directory(
        repo_root,
        TIKTOKEN_CACHE_DIR_ENV,
        os.path.join(state_path, "tiktoken-cache"),
        protected_paths=protected_paths,
    )
    if "PIP_RETRIES" not in os.environ:
        os.environ["PIP_RETRIES"] = "10"
    if "PIP_RESUME_RETRIES" not in os.environ:
        os.environ["PIP_RESUME_RETRIES"] = "10"
    apply_upstream_telemetry_opt_outs()
    process_temp_path = (
        resolve_windows_process_path(temp_path, directory=True) if is_windows() else temp_path
    )
    os.environ[TMPDIR_ENV] = process_temp_path
    os.environ[TEMP_ENV] = process_temp_path
    os.environ[TMP_ENV] = process_temp_path
    return RuntimeDirectoryEnvironment(
        state_path=state_path,
        locks_path=locks_path,
        playwright_browsers_path=playwright_browsers_path,
        temp_path=temp_path,
        pip_cache_path=pip_cache_path,
        tiktoken_cache_path=tiktoken_cache_path,
    )


def _resolve_directory(
    repo_root_path: str,
    env_name: str,
    default_path: str,
    *,
    zero_means_unset: bool = False,
    protected_paths: ExitStack | None = None,
) -> str:
    directory_path = resolve_runtime_directory_path(
        repo_root_path, env_name, default_path, zero_means_unset=zero_means_unset
    )
    if protected_paths is not None:
        retain_trusted_local_path(directory_path, protected_paths)
        create_retained_windows_directories(directory_path, protected_paths)
    else:
        os.makedirs(directory_path, exist_ok=True)
    os.environ[env_name] = directory_path
    return directory_path


def resolve_runtime_directory_path(
    repo_root_path: str,
    env_name: str,
    default_path: str,
    *,
    zero_means_unset: bool = False,
) -> str:
    configured_path = os.environ.get(env_name, "").strip()
    if configured_path and not (zero_means_unset and configured_path == "0"):
        directory_path = _absolute_configured_path(repo_root_path, configured_path)
    else:
        directory_path = os.path.abspath(default_path)
    return directory_path


def _absolute_configured_path(repo_root_path: str, configured_path: str) -> str:
    expanded_path = os.path.expanduser(os.path.expandvars(configured_path))
    if os.path.isabs(expanded_path):
        return os.path.abspath(expanded_path)
    return os.path.abspath(os.path.join(repo_root_path, expanded_path))


def resolve_startup_reservation_path(base_dir: str) -> str:
    locks_path = resolve_runtime_directory_path(
        base_dir, LOCKS_PATH_ENV, join_data_abs(base_dir, "state", "locks")
    )
    return os.path.join(locks_path, "soai.runtime.lock.d")


def resolve_inherited_startup_reservation(base_dir: str) -> str | None:
    inherited = os.environ.get(LAUNCHER_RUNTIME_LOCK_DIR_ENV, "")
    if not inherited:
        return None
    expected = resolve_startup_reservation_path(base_dir)
    if os.path.normcase(os.path.abspath(inherited)) != os.path.normcase(os.path.abspath(expected)):
        raise StateError("Startup reservation binding does not match the installed runtime.")
    return expected


@contextmanager
def preserve_runtime_directory_environment() -> Generator[None]:
    names = (
        SOAI_STATE_DIR_ENV,
        LOCKS_PATH_ENV,
        PLAYWRIGHT_BROWSERS_PATH_ENV,
        SOAI_TMP_DIR_ENV,
        PIP_CACHE_DIR_ENV,
        TIKTOKEN_CACHE_DIR_ENV,
        TMPDIR_ENV,
        TEMP_ENV,
        TMP_ENV,
    )
    environment = os.environ.copy()
    inherited = {name: environment.get(name) for name in names}
    try:
        yield
    finally:
        for name, value in inherited.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
