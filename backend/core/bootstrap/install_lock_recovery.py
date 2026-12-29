"""SoAI - Verified abandoned installation reservation recovery [backend/core/bootstrap/install_lock_recovery.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import math
import os
import secrets
from collections.abc import Callable
from contextlib import ExitStack

from core.bootstrap.install_locks import (
    InstallDirectoryLock,
    acquire_lock_dir,
    guard_windows_installer_gate,
    inherited_install_lock_is_valid,
    publish_install_lock_environment,
    read_lock_pid,
    read_lock_token,
    release_lock_dir,
)
from core.bootstrap.install_payload import ensure_installation_in_progress_marker
from core.bootstrap.lock import INSTALLATION_TRANSACTION_LOCK_FILENAME, acquire_interprocess_lock
from core.bootstrap.runtime_directories import LOCKS_PATH_ENV, resolve_runtime_directory_path
from core.errors.exceptions import ConflictError, StateError
from core.files.windows_managed_path_handles import (
    create_retained_windows_directories,
    retain_windows_path_ancestors,
)
from core.filesystem.exclusive_rename import rename_file_without_replacement
from core.filesystem.local_file_trust import retain_trusted_local_path
from core.filesystem.open_files import read_regular_file_no_symlink
from core.meta.paths import join_data_abs
from core.system.commands import run_argv_capture
from core.system.native_image_budget import native_image_allowance
from core.system.pid_liveness import pid_is_running
from core.system.process_birth import read_process_birth
from core.timing.constants import CONTROL_TIMEOUT_SEC, EXTENDED_TIMEOUT_SEC

__all__ = (
    "recover_posix_startup_install_locks",
    "recover_windows_install_lock",
    "recover_windows_startup_install_lock",
)

_MANAGED_RUNTIME_LOCK_DIRECTORY_NAME = "soai.managed_runtime.lock.d"


def _posix_lock_owner_still_running(owner_pid: int, owner_start_ms: int | None) -> bool:
    if not pid_is_running(owner_pid, raise_on_access_denied=True):
        return False
    if owner_start_ms is None:
        return True
    try:
        owner_matches = read_process_birth(owner_pid).created_at_ms == owner_start_ms
    except (FileNotFoundError, ProcessLookupError):
        owner_matches = False
    except PermissionError as exception:
        raise StateError(
            "Lock process identity cannot be inspected. Verify permissions and preserve its evidence."
        ) from exception
    return owner_matches


def recover_posix_startup_install_locks(repo_root_path: str) -> tuple[str, ...]:
    if os.name != "posix":
        raise StateError("POSIX lock recovery requires a POSIX host.")
    retained: list[str] = []
    with ExitStack() as resources:
        retain_trusted_local_path(repo_root_path, resources)
        admission_path = join_data_abs(
            repo_root_path, "locks", INSTALLATION_TRANSACTION_LOCK_FILENAME
        )
        retain_trusted_local_path(admission_path, resources)
        resources.enter_context(
            acquire_interprocess_lock(admission_path, timeout_sec=CONTROL_TIMEOUT_SEC)
        )
        startup_locks_path = resolve_runtime_directory_path(
            repo_root_path, LOCKS_PATH_ENV, join_data_abs(repo_root_path, "state", "locks")
        )
        for directory in (
            join_data_abs(repo_root_path, "state", "locks", "soai.install.lock.d"),
            os.path.join(startup_locks_path, "soai.runtime.lock.d"),
            os.path.join(startup_locks_path, _MANAGED_RUNTIME_LOCK_DIRECTORY_NAME),
        ):
            try:
                quarantine = _recover_posix_reservation(directory, resources)
            except FileNotFoundError as exception:
                if os.path.lexists(directory):
                    if os.path.basename(directory) == _MANAGED_RUNTIME_LOCK_DIRECTORY_NAME:
                        raise ConflictError(
                            "Managed runtime ownership changed during publication or release; retry verification."
                        ) from exception
                    raise
            else:
                if quarantine is not None:
                    retained.append(quarantine)
    return tuple(retained)


def _recover_posix_reservation(directory: str, resources: ExitStack) -> str | None:
    if not os.path.lexists(directory):
        return None
    retain_trusted_local_path(directory, resources)
    before = os.stat(directory, follow_symlinks=False)
    owner_pid = read_lock_pid(directory)
    if owner_pid is None:
        raise ConflictError("Lock ownership is incomplete; preserve its evidence.")
    token = read_lock_token(directory)
    token_path = os.path.join(directory, "token")
    start_path = os.path.join(directory, "owner-start-ms")
    if os.path.lexists(token_path) and token is None:
        raise StateError("Lock token is malformed. Preserve its evidence and use repair.")
    owner_start_ms: int | None = None
    if os.path.lexists(start_path):
        start_value = read_regular_file_no_symlink(start_path, max_bytes=64).strip()
        if token is None or not start_value.isdigit() or not 0 < int(start_value) <= 2**63 - 1:
            raise StateError(
                "Lock process identity is malformed. Preserve its evidence and use repair."
            )
        owner_start_ms = int(start_value)
    if _posix_lock_owner_still_running(owner_pid, owner_start_ms):
        return None
    for record_name in ("pid", "token", "owner-start-ms"):
        record_path = os.path.join(directory, record_name)
        if os.path.lexists(record_path):
            retain_trusted_local_path(record_path, resources)
    after = os.stat(directory, follow_symlinks=False)
    if (before.st_dev, before.st_ino) != (after.st_dev, after.st_ino) or read_lock_pid(
        directory
    ) != owner_pid:
        raise StateError("Lock generation changed during recovery. Preserve it and retry.")
    if read_lock_token(directory) != token:
        raise StateError("Lock token changed during recovery. Preserve it and retry.")
    quarantine = os.path.join(
        os.path.dirname(directory),
        f".soai-abandoned-{os.path.basename(directory)}-{secrets.token_hex(16)}",
    )
    rename_file_without_replacement(directory, quarantine)
    return quarantine


def recover_windows_install_lock(lock_dir: str, launcher_path: str) -> bool:
    if os.name != "nt":
        return False
    allowance = native_image_allowance(EXTENDED_TIMEOUT_SEC, roots=(launcher_path,))
    result = run_argv_capture(
        [launcher_path, "--recover-install-lock", lock_dir],
        check=True,
        timeout=math.ceil(allowance.seconds),
        encoding="utf-8",
        errors="strict",
    )
    return bool(result.stdout.strip())


def recover_windows_startup_install_lock(
    repo_root_path: str, check_transaction_admission: Callable[[str], None]
) -> bool:
    with ExitStack() as admission:
        admission.enter_context(guard_windows_installer_gate())
        retain_windows_path_ancestors(repo_root_path, admission)
        admission.enter_context(
            acquire_interprocess_lock(
                join_data_abs(repo_root_path, "locks", INSTALLATION_TRANSACTION_LOCK_FILENAME),
                timeout_sec=CONTROL_TIMEOUT_SEC,
            )
        )
        lock_dir = join_data_abs(repo_root_path, "state", "locks", "soai.install.lock.d")
        recover_windows_install_lock(lock_dir, os.path.join(repo_root_path, "soai.exe"))
        if os.path.isdir(lock_dir):
            return False
        for runtime_lock_dir in _windows_runtime_lock_directories(repo_root_path):
            retain_trusted_local_path(runtime_lock_dir, admission, allow_windows_leaf_rename=True)
            recover_windows_install_lock(runtime_lock_dir, os.path.join(repo_root_path, "soai.exe"))
            if os.path.lexists(runtime_lock_dir):
                return False
        check_transaction_admission(repo_root_path)
        marker_path = os.path.join(repo_root_path, ".soai_install_in_progress")
        if os.path.isfile(marker_path):
            raise StateError(
                "An interrupted SoAI installation requires repair. Run the SoAI installer again before starting.",
                details={"marker_path": marker_path},
                operation="bootstrap.install.recover_abandoned_installation",
            )
        return True


def admit_windows_installation_preparation(
    repo_root_path: str,
    check_transaction_admission: Callable[[str], None],
    resources: ExitStack,
) -> InstallDirectoryLock | None:
    lock_dir = join_data_abs(repo_root_path, "state", "locks", "soai.install.lock.d")
    inherited = inherited_install_lock_is_valid(lock_dir)
    resources.enter_context(guard_windows_installer_gate(inherited=inherited))
    volume, relative = os.path.splitdrive(repo_root_path)
    drive_child_target = inherited and len(volume) == 2 and os.path.dirname(relative) == os.sep
    retain_trusted_local_path(
        os.path.join(repo_root_path, "soai.exe") if drive_child_target else repo_root_path,
        resources,
    )
    if inherited:
        return None
    create_retained_windows_directories(join_data_abs(repo_root_path, "locks"), resources)
    create_retained_windows_directories(join_data_abs(repo_root_path, "state", "locks"), resources)
    with acquire_interprocess_lock(
        join_data_abs(repo_root_path, "locks", INSTALLATION_TRANSACTION_LOCK_FILENAME),
        timeout_sec=CONTROL_TIMEOUT_SEC,
    ):
        check_transaction_admission(repo_root_path)
        recover_windows_install_lock(lock_dir, os.path.join(repo_root_path, "soai.exe"))
        for runtime_lock_dir in _windows_runtime_lock_directories(repo_root_path):
            retain_trusted_local_path(runtime_lock_dir, resources, allow_windows_leaf_rename=True)
            if os.path.lexists(runtime_lock_dir):
                recover_windows_install_lock(
                    runtime_lock_dir, os.path.join(repo_root_path, "soai.exe")
                )
            if os.path.lexists(runtime_lock_dir):
                raise ConflictError(
                    "SoAI is starting or running. Stop it before installing dependencies."
                )
        lock = acquire_lock_dir(lock_dir)
        with ExitStack() as lock_acquisition:
            lock_acquisition.callback(release_lock_dir, lock)
            publish_install_lock_environment(lock)
            ensure_installation_in_progress_marker(repo_root_path)
            lock_acquisition.pop_all()
        return lock


def _windows_runtime_lock_directories(repo_root_path: str) -> tuple[str, ...]:
    native = join_data_abs(repo_root_path, "state", "locks", "soai.runtime.lock.d")
    configured = os.path.join(
        resolve_runtime_directory_path(
            repo_root_path, LOCKS_PATH_ENV, join_data_abs(repo_root_path, "state", "locks")
        ),
        "soai.runtime.lock.d",
    )
    return tuple(dict.fromkeys((native, configured)))
