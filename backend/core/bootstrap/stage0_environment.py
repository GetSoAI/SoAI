"""SoAI - Stage-zero bootstrap environment helpers [backend/core/bootstrap/stage0_environment.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
import shutil
import sys
import uuid

from core.bootstrap.install_locks import (
    acquire_lock_dir,
    publish_lock_owner,
    read_lock_pid,
    require_lock_owner_identity,
)
from core.bootstrap.launch_console import emit
from core.bootstrap.lock import (
    INSTALLATION_TRANSACTION_LOCK_FILENAME,
    acquire_interprocess_lock,
    require_no_foreign_install_lock,
)
from core.bootstrap.offline_mode import read_yaml_boolean_key
from core.bootstrap.runtime_directories import (
    LAUNCHER_RUNTIME_LOCK_DIR_ENV,
    ensure_runtime_directory_environment,
    resolve_inherited_startup_reservation,
    resolve_startup_reservation_path,
)
from core.bootstrap.venv_paths import get_venv_path, get_venv_python_executable
from core.config.file_permissions import secure_runtime_config_paths
from core.errors.exceptions import ConflictError, SoAIError, StateError
from core.filesystem.descriptor_io import open_descriptor
from core.filesystem.path_coercion import normalize_filesystem_path
from core.meta.paths import get_config_yaml_path, join_data_abs
from core.system.process_birth import read_process_ancestor_birth
from core.system.process_launcher import SUBPROCESS_RECOVERABLE_EXCEPTIONS
from core.system.process_replacement import replace_current_process
from core.timing.constants import CONTROL_TIMEOUT_SEC

__all__ = (
    "ensure_stage0_config_yaml_exists",
    "ensure_stage0_startup_reservation",
    "require_startup_reservation_owner",
    "ensure_stage0_soai_python_version",
    "is_running_in_soai_venv",
    "is_stage0_offline_mode_enabled",
    "relaunch_in_venv",
    "relaunch_in_venv_or_emit_failure",
    "repo_root",
    "resolve_stage0_config_path",
    "WINDOWS_INSTALLATION_PREPARATION_EXCEPTIONS",
)

MINIMUM_PYTHON_VERSION: tuple[int, int] = (3, 13)
RELAUNCH_FAILURE_EXCEPTIONS: tuple[type[BaseException], ...] = (
    *SUBPROCESS_RECOVERABLE_EXCEPTIONS,
    ValueError,
)
WINDOWS_INSTALLATION_PREPARATION_EXCEPTIONS: tuple[type[Exception], ...] = (
    RuntimeError,
    ValueError,
    SoAIError,
    *SUBPROCESS_RECOVERABLE_EXCEPTIONS,
)


def ensure_stage0_startup_reservation(base_dir: str) -> None:
    directory = resolve_startup_reservation_path(base_dir)
    with acquire_interprocess_lock(
        join_data_abs(base_dir, "locks", INSTALLATION_TRANSACTION_LOCK_FILENAME),
        timeout_sec=CONTROL_TIMEOUT_SEC,
    ):
        require_no_foreign_install_lock(base_dir)
        resolve_inherited_startup_reservation(base_dir)
        if not os.path.lexists(directory):
            acquire_lock_dir(directory, timeout_seconds=0)
        else:
            owner_pid = require_startup_reservation_owner(base_dir)
            if owner_pid != os.getpid():
                publish_lock_owner(directory, os.getpid())
        os.environ[LAUNCHER_RUNTIME_LOCK_DIR_ENV] = directory


def require_startup_reservation_owner(base_dir: str) -> int:
    directory = resolve_startup_reservation_path(base_dir)
    inherited = resolve_inherited_startup_reservation(base_dir)
    owner_pid = read_lock_pid(directory)
    if owner_pid is None:
        raise ConflictError("Startup ownership is incomplete; preserve it for repair.")
    require_lock_owner_identity(directory, owner_pid)
    if owner_pid != os.getpid() and (
        inherited is None or read_process_ancestor_birth(os.getpid(), owner_pid) is None
    ):
        raise ConflictError("Another startup owns the installation; wait before retrying.")
    return owner_pid


def repo_root() -> str:
    module_dir = os.path.dirname(__file__)
    return os.path.abspath(os.path.join(module_dir, os.pardir, os.pardir, os.pardir))


def ensure_stage0_soai_python_version() -> None:
    version_info = sys.version_info
    current_version_tuple = (int(version_info.major), int(version_info.minor))
    if current_version_tuple >= MINIMUM_PYTHON_VERSION:
        return
    min_version = f"{MINIMUM_PYTHON_VERSION[0]}.{MINIMUM_PYTHON_VERSION[1]}"
    current_version = f"{version_info.major}.{version_info.minor}.{version_info.micro}"
    raise StateError(
        f"SoAI requires Python {min_version} or later, but you are running Python {current_version}.\nPlease start SoAI through its managed runtime launcher.",
    )


def is_running_in_soai_venv(repo_root_path: str) -> bool:
    expected_python = os.path.realpath(
        normalize_filesystem_path(get_venv_python_executable(get_venv_path(repo_root_path)))
    )
    return os.path.realpath(normalize_filesystem_path(sys.executable)) == expected_python


def relaunch_in_venv(repo_root_path: str, *, entrypoint_path: str) -> int:
    python_executable = get_venv_python_executable(get_venv_path(repo_root_path))
    if not os.path.exists(python_executable):
        raise FileNotFoundError(
            f"Cannot relaunch because managed Python is missing at '{python_executable}'.",
        )
    ensure_runtime_directory_environment(repo_root_path)
    return replace_current_process([python_executable, entrypoint_path, *sys.argv[1:]])


def relaunch_in_venv_or_emit_failure(repo_root_path: str, *, entrypoint_path: str) -> bool:
    emit("INFO", "Launching SoAI managed environment...")
    relaunch_failed = False
    exit_code = 1
    try:
        exit_code = relaunch_in_venv(repo_root_path, entrypoint_path=entrypoint_path)
    except RELAUNCH_FAILURE_EXCEPTIONS as exception:
        emit(
            "ERROR",
            f"FATAL: Managed environment is missing or invalid: {type(exception).__name__}: {exception}",
        )
        relaunch_failed = True
    if relaunch_failed:
        return False
    return exit_code == 0


def resolve_stage0_config_path(repo_root_path: str) -> str:
    configured_path = os.environ.get("SOAI_CONFIG_PATH", "").strip()
    if configured_path:
        expanded = os.path.expanduser(os.path.expandvars(configured_path))
        if not os.path.isabs(expanded):
            expanded = os.path.join(repo_root_path, expanded)
        return os.path.abspath(expanded)
    return get_config_yaml_path(repo_root_path)


def ensure_stage0_config_yaml_exists(repo_root_path: str) -> None:
    config_path = resolve_stage0_config_path(repo_root_path)
    if os.path.isfile(config_path):
        secure_runtime_config_paths(config_path, f"{config_path}.backup")
        return
    default_config_path = join_data_abs(repo_root_path, "config", "config.default.yaml")
    if not os.path.isfile(default_config_path):
        return
    config_dir = os.path.dirname(config_path)
    if config_dir:
        os.makedirs(config_dir, exist_ok=True)
    temp_path = f"{config_path}.tmp.{os.getpid()}.{uuid.uuid4().hex}"
    try:
        descriptor = open_descriptor(temp_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "wb") as target_handle:
            secure_runtime_config_paths(temp_path)
            with open(default_config_path, "rb") as source_handle:
                shutil.copyfileobj(source_handle, target_handle)
                target_handle.flush()
                os.fsync(target_handle.fileno())
        os.replace(temp_path, config_path)
    finally:
        if os.path.exists(temp_path):
            os.unlink(temp_path)


def is_stage0_offline_mode_enabled(repo_root_path: str) -> bool:
    config_path = resolve_stage0_config_path(repo_root_path)
    return bool(read_yaml_boolean_key(config_path, key="SYSTEM.RUNTIME.STAY_OFFLINE"))
