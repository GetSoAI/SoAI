"""SoAI - Serialized launcher startup ownership [backend/core/bootstrap/background_runtime_lock.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os

import psutil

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
from core.bootstrap.runtime_directories import (
    LAUNCHER_RUNTIME_LOCK_DIR_ENV,
    resolve_inherited_startup_reservation,
    resolve_startup_reservation_path,
)
from core.bootstrap.runtime_record_path import resolve_runtime_record_path
from core.errors.exceptions import ConflictError, SoAIError, StateError
from core.logging.trace import get_logger
from core.meta.paths import join_data_abs
from core.runtime.instance_record import (
    read_verified_runtime_instance_record,
    runtime_record_process_descends_from,
)
from core.runtime.process_identity import is_soai_instance_process
from core.runtime.process_identity_signals import read_process_create_time_ns
from core.system.process_birth import read_process_ancestor_birth
from core.timing.constants import CONTROL_TIMEOUT_SEC

LOGGER_NAME = "SoAI.core.bootstrap.background_runtime_lock"


def ensure_launcher_runtime_reservation(base_dir: str) -> None:
    directory = resolve_startup_reservation_path(base_dir)
    with acquire_interprocess_lock(
        join_data_abs(base_dir, "locks", INSTALLATION_TRANSACTION_LOCK_FILENAME),
        timeout_sec=CONTROL_TIMEOUT_SEC,
    ):
        require_no_foreign_install_lock(base_dir)
        inherited = resolve_inherited_startup_reservation(base_dir)
        if os.path.lexists(directory):
            owner_pid = read_lock_pid(directory)
            if owner_pid is None:
                raise ConflictError("Startup ownership is incomplete; use repair before starting.")
            try:
                owner = psutil.Process(owner_pid)
                require_lock_owner_identity(directory, owner.pid)
                if owner_pid != os.getpid():
                    if inherited is None or all(
                        parent.pid != owner_pid for parent in psutil.Process().parents()
                    ):
                        raise ConflictError(
                            "Another startup owns the installation; wait for it before retrying."
                        )
                    command = owner.cmdline()
                    if not is_soai_instance_process(
                        command, markers=[owner.cwd(), owner.exe(), *command], base_dir=base_dir
                    ):
                        raise StateError("Inherited startup does not identify a backend process.")
                    publish_lock_owner(directory, os.getpid())
            except psutil.Error as exception:
                raise ConflictError(
                    "Startup ownership cannot be verified; preserve it for repair."
                ) from exception
        else:
            acquire_lock_dir(directory, timeout_seconds=0)
        os.environ[LAUNCHER_RUNTIME_LOCK_DIR_ENV] = directory


def transfer_launcher_runtime_lock(child_pid: int, *, base_dir: str, expected_edition: str) -> bool:
    try:
        directory = resolve_inherited_startup_reservation(base_dir)
        if directory is None:
            return True
        with acquire_interprocess_lock(
            join_data_abs(base_dir, "locks", INSTALLATION_TRANSACTION_LOCK_FILENAME),
            timeout_sec=CONTROL_TIMEOUT_SEC,
        ):
            child = psutil.Process(child_pid)
            if all(parent.pid != os.getpid() for parent in child.parents()):
                raise StateError("Startup transfer requires a live child process.")
            if not os.path.lexists(directory):
                record = read_verified_runtime_instance_record(
                    resolve_runtime_record_path(base_dir, logger=get_logger(LOGGER_NAME)),
                    base_dir=base_dir,
                    expected_edition=expected_edition,
                )
                if record is not None and (
                    record.pid == child_pid
                    or runtime_record_process_descends_from(
                        record,
                        child_pid,
                        ancestor_create_time_ns=read_process_create_time_ns(child),
                    )
                ):
                    return True
                raise StateError(
                    "Startup reservation disappeared before a verified backend handoff."
                )
            owner_pid = read_lock_pid(directory)
            if (
                owner_pid is not None
                and owner_pid != os.getpid()
                and (
                    owner_pid == child_pid
                    or read_process_ancestor_birth(owner_pid, child_pid) is not None
                )
            ):
                require_lock_owner_identity(directory, owner_pid)
                return True
            if owner_pid != os.getpid():
                raise StateError("Startup reservation is no longer owned by the invoking process.")
            require_lock_owner_identity(directory, os.getpid())
            publish_lock_owner(directory, child.pid)
        return True
    except (OSError, SoAIError, psutil.Error) as exception:
        emit(
            "ERROR",
            f"Startup ownership transfer failed: {type(exception).__name__}. Preserve the reservation and use repair.",
        )
    return False


def release_launcher_runtime_lock_if_owned(*, base_dir: str) -> None:
    directory = resolve_inherited_startup_reservation(base_dir)
    if directory is None or not os.path.lexists(directory):
        return
    with acquire_interprocess_lock(
        join_data_abs(base_dir, "locks", INSTALLATION_TRANSACTION_LOCK_FILENAME),
        timeout_sec=CONTROL_TIMEOUT_SEC,
    ):
        if read_lock_pid(directory) != os.getpid():
            return
        require_lock_owner_identity(directory, os.getpid())
        for name in ("owner-start-ms", "token", "pid"):
            try:
                os.unlink(os.path.join(directory, name))
            except FileNotFoundError as exception:
                if name == "pid":
                    raise StateError("Startup reservation changed during release.") from exception
        os.rmdir(directory)


__all__ = (
    "ensure_launcher_runtime_reservation",
    "release_launcher_runtime_lock_if_owned",
    "transfer_launcher_runtime_lock",
)
