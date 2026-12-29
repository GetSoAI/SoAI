"""SoAI - Offline initial-user installation ownership [backend/app/cli/initial_user_admission.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
import secrets
from collections.abc import Generator
from contextlib import ExitStack, contextmanager

import psutil

from app.installation_transaction_admission import guard_installation_transaction_admission
from core.bootstrap.install_locks import (
    INSTALL_LOCK_ENV,
    INSTALL_LOCK_OWNER_START_ENV,
    INSTALL_LOCK_TOKEN_ENV,
    InstallDirectoryLock,
    acquire_lock_dir,
    guard_windows_installer_gate,
    publish_install_lock_environment,
    read_lock_pid,
    read_lock_token,
    release_lock_dir,
)
from core.bootstrap.install_payload import validate_existing_install_edition
from core.bootstrap.lock import INSTALLATION_TRANSACTION_LOCK_FILENAME, acquire_interprocess_lock
from core.bootstrap.provisioning_arguments import parse_provisioning_arguments
from core.bootstrap.runtime_directories import LOCKS_PATH_ENV, resolve_runtime_directory_path
from core.errors.exceptions import ConflictError, SoAIError, StateError
from core.files.path_policy import is_same_path
from core.files.windows_managed_path_handles import retain_windows_path_ancestors
from core.filesystem.local_file_trust import retain_trusted_local_path
from core.filesystem.open_files import read_regular_file_no_symlink
from core.filesystem.path_coercion import remove_windows_path_namespace
from core.meta.paths import join_data_abs
from core.system.process_birth import read_process_birth
from core.timing.constants import CONTROL_TIMEOUT_SEC


def _reservation_paths(base_dir: str) -> tuple[str, str]:
    install_directory = join_data_abs(base_dir, "state", "locks", "soai.install.lock.d")
    runtime_directory = os.path.join(
        (
            join_data_abs(base_dir, "state", "locks")
            if os.name == "nt"
            else resolve_runtime_directory_path(
                base_dir, LOCKS_PATH_ENV, join_data_abs(base_dir, "state", "locks")
            )
        ),
        "soai.runtime.lock.d",
    )
    return install_directory, runtime_directory


def _adopt_install_reservation(
    base_dir: str, *, allow_native_parent: bool
) -> tuple[InstallDirectoryLock, InstallDirectoryLock]:
    install_directory, runtime_directory = _reservation_paths(base_dir)
    inherited_path = os.environ.get(INSTALL_LOCK_ENV, "")
    expected_token = os.environ.get(INSTALL_LOCK_TOKEN_ENV, "")
    expected_start = os.environ.get(INSTALL_LOCK_OWNER_START_ENV, "")
    if (
        not inherited_path
        or not is_same_path(
            remove_windows_path_namespace(inherited_path),
            remove_windows_path_namespace(install_directory),
        )
        or not expected_start.isdigit()
        or not expected_token
    ):
        raise StateError("Provisioning ownership is missing. Use the installed edition launcher.")
    owner_pid = read_lock_pid(install_directory)
    if owner_pid is None or read_lock_pid(runtime_directory) != owner_pid:
        raise StateError(
            "Provisioning reservations disagree. Preserve the lock evidence and use repair."
        )
    try:
        owner = psutil.Process(owner_pid)
        if owner_pid != os.getpid():
            if not allow_native_parent or all(
                parent.pid != owner_pid for parent in psutil.Process().parents()
            ):
                raise StateError("Provisioning reservation belongs to another process.")
            if not is_same_path(
                remove_windows_path_namespace(owner.exe()),
                remove_windows_path_namespace(os.path.join(base_dir, "soai.exe")),
            ):
                raise StateError("Provisioning requires the installed native launcher parent.")
            invocation = parse_provisioning_arguments(owner.cmdline()[1:])
            if invocation is None or invocation.action != "provision":
                raise StateError("The native parent does not own a provisioning operation.")
        if (
            read_process_birth(owner.pid).created_at_ms != int(expected_start)
            or not owner.is_running()
        ):
            raise StateError("Provisioning process ownership changed. Retry through the launcher.")
    except (OSError, psutil.Error) as exception:
        raise StateError(
            "Provisioning process ownership cannot be verified. Use repair before retrying."
        ) from exception
    reservations: list[InstallDirectoryLock] = []
    for directory in (install_directory, runtime_directory):
        identity = os.stat(directory, follow_symlinks=False)
        token = read_lock_token(directory)
        start_value = read_regular_file_no_symlink(
            os.path.join(directory, "owner-start-ms"), max_bytes=64
        )
        if token is None or start_value.strip() != expected_start.encode("ascii"):
            raise StateError("Provisioning reservation metadata changed. Preserve it for repair.")
        if directory == install_directory and not secrets.compare_digest(token, expected_token):
            raise StateError(
                "Provisioning reservation generation changed. Retry through the launcher."
            )
        if os.path.islink(directory) or not os.path.isdir(directory):
            raise StateError("Provisioning reservation is not a regular directory.")
        reservations.append(
            InstallDirectoryLock(directory, token, identity.st_dev, identity.st_ino)
        )
    return reservations[0], reservations[1]


def _reject_installation_barriers(base_dir: str) -> None:
    if os.path.lexists(os.path.join(base_dir, ".soai_install_in_progress")):
        raise ConflictError(
            "Installation is incomplete. Finish the installed edition's repair workflow first."
        )
    if os.path.lexists(join_data_abs(base_dir, "locks", "soai.update.lock.d")):
        raise ConflictError(
            "An update is active or needs recovery. Complete it before provisioning."
        )


def _reservation_still_owned(path: str, reservation: InstallDirectoryLock) -> bool:
    identity = os.stat(path, follow_symlinks=False)
    return (
        is_same_path(path, reservation.path)
        and (identity.st_dev, identity.st_ino) == (reservation.device, reservation.inode)
        and read_lock_token(path) == reservation.token
    )


@contextmanager
def guard_initial_user_reservation(base_dir: str, *, edition: str, adopt: bool) -> Generator[None]:
    base_dir = os.path.realpath(base_dir)
    validate_existing_install_edition(base_dir, edition)
    if os.name == "nt" and not adopt:
        raise StateError(
            "Use soai.exe --provision-initial-user from a privileged terminal; direct Python provisioning is unavailable."
        )
    install_directory, runtime_directory = _reservation_paths(base_dir)
    lock_path = join_data_abs(base_dir, "locks", INSTALLATION_TRANSACTION_LOCK_FILENAME)
    with ExitStack() as resources:
        retain_trusted_local_path(base_dir, resources)
        retain_trusted_local_path(install_directory, resources)
        retain_trusted_local_path(runtime_directory, resources)
        retain_trusted_local_path(lock_path, resources)
        configured_startup_directory = (
            os.path.join(
                resolve_runtime_directory_path(
                    base_dir, LOCKS_PATH_ENV, join_data_abs(base_dir, "state", "locks")
                ),
                "soai.runtime.lock.d",
            )
            if os.name == "nt"
            else runtime_directory
        )
        if not is_same_path(configured_startup_directory, runtime_directory):
            retain_trusted_local_path(configured_startup_directory, resources)
        resources.enter_context(guard_windows_installer_gate(inherited=adopt and os.name == "nt"))
        retain_windows_path_ancestors(base_dir, resources)
        if adopt:
            resources.enter_context(
                acquire_interprocess_lock(lock_path, timeout_sec=CONTROL_TIMEOUT_SEC)
            )
            if not is_same_path(
                configured_startup_directory, runtime_directory
            ) and os.path.lexists(configured_startup_directory):
                raise ConflictError(
                    "Another startup owns the configured runtime directory. Complete it or recover its ownership before provisioning."
                )
            install_lock, runtime_lock = _adopt_install_reservation(
                base_dir, allow_native_parent=os.name == "nt"
            )
            with guard_installation_transaction_admission(
                base_dir,
                installation_lock_held=True,
                inherited_install_lock_validator=lambda path: _reservation_still_owned(
                    path, install_lock
                ),
            ):
                _reject_installation_barriers(base_dir)
                try:
                    yield
                finally:
                    if os.name != "nt":
                        release_lock_dir(runtime_lock)
                        release_lock_dir(install_lock)
            return
        with acquire_interprocess_lock(lock_path, timeout_sec=CONTROL_TIMEOUT_SEC):
            if os.path.lexists(install_directory) or os.path.lexists(runtime_directory):
                raise ConflictError(
                    "Another installation, startup or maintenance owner is active or needs recovery. Complete it before provisioning."
                )
            with guard_installation_transaction_admission(base_dir, installation_lock_held=True):
                _reject_installation_barriers(base_dir)
                install_lock = acquire_lock_dir(install_directory, timeout_seconds=0)
                try:
                    runtime_lock = acquire_lock_dir(runtime_directory, timeout_seconds=0)
                except (OSError, SoAIError):
                    release_lock_dir(install_lock)
                    raise
                publish_install_lock_environment(install_lock)
        try:
            yield
        finally:
            with acquire_interprocess_lock(lock_path, timeout_sec=CONTROL_TIMEOUT_SEC):
                release_lock_dir(runtime_lock)
                release_lock_dir(install_lock)


__all__ = ("guard_initial_user_reservation",)
