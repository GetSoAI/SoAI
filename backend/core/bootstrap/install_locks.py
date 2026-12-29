"""SoAI - Directory lock helpers for install flows [backend/core/bootstrap/install_locks.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import ctypes
import os
import secrets
import time
from collections.abc import Generator
from contextlib import contextmanager
from ctypes import wintypes
from dataclasses import dataclass

from core.bootstrap.install_filesystem import unlink_if_exists
from core.errors.exceptions import ConflictError, SoAIError, SoAITimeoutError, StateError
from core.files.windows_handle_operations import close_windows_handle
from core.filesystem.atomic_writes import atomic_write_text_content
from core.filesystem.open_files import create_binary_owner_only, read_regular_file_no_symlink
from core.filesystem.path_coercion import normalize_filesystem_path
from core.system.pid_liveness import pid_is_running
from core.system.process_birth import read_process_ancestor_birth, read_process_birth
from core.system.windows_ctypes import last_windows_error, load_kernel32
from core.timing.sleep import sleep_seconds

__all__ = (
    "FRESH_INSTALLATION_TARGET_ENV",
    "INSTALL_LOCK_ENV",
    "INSTALL_LOCK_TOKEN_ENV",
    "INSTALL_LOCK_OWNER_START_ENV",
    "InstallDirectoryLock",
    "guard_windows_installer_gate",
    "inherited_install_lock_is_valid",
    "publish_install_lock_environment",
    "build_install_lock_environment",
    "acquire_lock_dir",
    "lock_dir_has_live_owner",
    "read_lock_pid",
    "require_lock_owner_identity",
    "publish_lock_owner",
    "read_lock_token",
    "release_lock_dir",
    "wait_for_lock_dir_clear",
)

INSTALL_LOCK_ENV = "SOAI_INSTALL_LOCK_HELD_PATH"
FRESH_INSTALLATION_TARGET_ENV = "SOAI_INSTALL_FRESH_TARGET"
INSTALL_LOCK_TOKEN_ENV = "SOAI_INSTALL_LOCK_HELD_TOKEN"
INSTALL_LOCK_OWNER_START_ENV = "SOAI_INSTALL_LOCK_OWNER_START_MS"
LOCK_TIMEOUT_SECONDS = 1200.0
LOCK_TOKEN_HEX_LENGTH = 64


@dataclass(frozen=True, slots=True)
class InstallDirectoryLock:
    path: str
    token: str
    device: int
    inode: int


def acquire_lock_dir(
    lock_dir: str, *, timeout_seconds: float = LOCK_TIMEOUT_SECONDS
) -> InstallDirectoryLock:
    resolved_lock_dir = os.path.abspath(lock_dir)
    try:
        owner_start_ms = read_process_birth(os.getpid()).created_at_ms
    except (OSError, SoAIError) as exception:
        raise StateError(
            "Cannot verify installation process ownership before creating its lock."
        ) from exception
    parent_dir = os.path.dirname(resolved_lock_dir)
    if parent_dir:
        os.makedirs(normalize_filesystem_path(parent_dir), exist_ok=True)
    start = time.monotonic()
    missing_pid_started: float | None = None
    while True:
        try:
            os.mkdir(normalize_filesystem_path(resolved_lock_dir))
            identity = os.stat(normalize_filesystem_path(resolved_lock_dir), follow_symlinks=False)
            try:
                _write_pid_file(resolved_lock_dir)
                _write_token_file(resolved_lock_dir)
                with create_binary_owner_only(
                    os.path.join(resolved_lock_dir, "owner-start-ms")
                ) as handle:
                    handle.write(f"{owner_start_ms}\n".encode("ascii"))
            except OSError:
                current = os.stat(
                    normalize_filesystem_path(resolved_lock_dir), follow_symlinks=False
                )
                if (current.st_dev, current.st_ino) == (identity.st_dev, identity.st_ino):
                    _remove_owned_lock_files(resolved_lock_dir)
                raise
            token = read_lock_token(resolved_lock_dir)
            if token is None:
                raise StateError("Install lock publication did not produce an ownership token.")
            identity = os.stat(normalize_filesystem_path(resolved_lock_dir), follow_symlinks=False)
            return InstallDirectoryLock(resolved_lock_dir, token, identity.st_dev, identity.st_ino)
        except FileExistsError as exception:
            missing_pid_started = _clear_stale_lock(
                resolved_lock_dir,
                missing_pid_started=missing_pid_started,
            )
            if time.monotonic() - start >= timeout_seconds:
                raise SoAITimeoutError(
                    "Timed out waiting for SoAI install lock.",
                    details={"lock_dir": resolved_lock_dir},
                    operation="bootstrap.install.acquire_lock_dir",
                ) from exception
            sleep_seconds(1.0)


def release_lock_dir(lock: InstallDirectoryLock) -> None:
    lock_dir = lock.path
    identity = os.stat(normalize_filesystem_path(lock_dir), follow_symlinks=False)
    if (identity.st_dev, identity.st_ino) != (lock.device, lock.inode) or read_lock_token(
        lock_dir
    ) != lock.token:
        raise StateError("Install lock ownership changed; foreign lock evidence has been retained.")
    _remove_owned_lock_files(lock_dir)
    if os.environ.get(INSTALL_LOCK_TOKEN_ENV, "") == lock.token:
        for name in (INSTALL_LOCK_ENV, INSTALL_LOCK_TOKEN_ENV, INSTALL_LOCK_OWNER_START_ENV):
            os.environ.pop(name, None)


def lock_dir_has_live_owner(lock_dir: str) -> bool:
    if not os.path.isdir(lock_dir):
        return False
    pid = read_lock_pid(lock_dir)
    if pid is None:
        return True
    if pid_is_running(pid):
        return True
    return False


def wait_for_lock_dir_clear(lock_dir: str) -> None:
    start = time.monotonic()
    missing_pid_started: float | None = None
    while os.path.isdir(lock_dir):
        missing_pid_started = _clear_stale_lock(
            lock_dir,
            missing_pid_started=missing_pid_started,
        )
        if not os.path.isdir(lock_dir):
            return
        if time.monotonic() - start >= LOCK_TIMEOUT_SECONDS:
            raise SoAITimeoutError(
                "Timed out waiting for SoAI install lock to clear.",
                details={"lock_dir": lock_dir},
                operation="bootstrap.install.wait_for_lock_dir_clear",
            )
        sleep_seconds(1.0)


def _write_pid_file(lock_dir: str) -> None:
    pid_file = os.path.join(lock_dir, "pid")
    with open(
        normalize_filesystem_path(pid_file), "x", encoding="utf-8", errors="strict"
    ) as handle:
        handle.write(f"{os.getpid()}\n")


def _write_token_file(lock_dir: str) -> None:
    token_file = os.path.join(lock_dir, "token")
    token = f"{secrets.token_hex(LOCK_TOKEN_HEX_LENGTH // 2)}\n".encode("ascii")
    with create_binary_owner_only(token_file) as handle:
        handle.write(token)


def _clear_stale_lock(lock_dir: str, *, missing_pid_started: float | None) -> float | None:
    pid = read_lock_pid(lock_dir)
    if pid is not None:
        if not pid_is_running(pid):
            raise StateError(
                "An abandoned install lock requires verified recovery; its evidence has been retained."
            )
        return None
    if missing_pid_started is None:
        return time.monotonic()
    return missing_pid_started


def _remove_owned_lock_files(lock_dir: str) -> None:
    if set(os.listdir(lock_dir)) - {"pid", "token", "owner-start-ms"}:
        raise StateError("Unrecognized ownership evidence has been retained for repair.")
    unlink_if_exists(os.path.join(lock_dir, "owner-start-ms"))
    unlink_if_exists(os.path.join(lock_dir, "token"))
    unlink_if_exists(os.path.join(lock_dir, "pid"))
    os.rmdir(normalize_filesystem_path(lock_dir))


def _read_lock_evidence(lock_dir: str, name: str, maximum_bytes: int) -> str | None:
    try:
        evidence = (
            read_regular_file_no_symlink(os.path.join(lock_dir, name), max_bytes=maximum_bytes)
            .decode("ascii")
            .strip()
        )
    except (OSError, UnicodeError, SoAIError):
        evidence = None

    return evidence


def read_lock_pid(lock_dir: str) -> int | None:
    text = _read_lock_evidence(lock_dir, "pid", 64)
    if text is None or not text.isdigit():
        return None
    pid = int(text)
    return pid if 0 < pid <= 2**31 - 1 else None


def read_lock_token(lock_dir: str) -> str | None:
    token = _read_lock_evidence(lock_dir, "token", LOCK_TOKEN_HEX_LENGTH + 2)
    if token is None:
        return None
    if len(token) != LOCK_TOKEN_HEX_LENGTH:
        return None
    if any(character not in "0123456789abcdef" for character in token):
        return None
    return token


def require_lock_owner_identity(directory: str, owner_pid: int) -> None:
    start_path = os.path.join(directory, "owner-start-ms")
    if not os.path.lexists(start_path):
        if read_lock_token(directory) is not None:
            raise StateError("Reservation publication is incomplete; preserve it for repair.")
        return
    stored = read_regular_file_no_symlink(start_path, max_bytes=64).strip()
    if stored != str(read_process_birth(owner_pid).created_at_ms).encode(
        "ascii"
    ) or not pid_is_running(owner_pid, raise_on_access_denied=True):
        raise StateError("Reservation process identity changed; preserve it for repair.")


def publish_lock_owner(directory: str, owner_pid: int) -> None:
    start_path = os.path.join(directory, "owner-start-ms")
    if os.path.lexists(start_path) or read_lock_token(directory) is not None:
        atomic_write_text_content(
            start_path,
            f"{read_process_birth(owner_pid).created_at_ms}\n",
            file_mode=0o600,
            fsync=True,
        )
    atomic_write_text_content(
        os.path.join(directory, "pid"), f"{owner_pid}\n", file_mode=0o600, fsync=True
    )


def inherited_install_lock_is_valid(lock_dir: str) -> bool:
    if (
        os.path.islink(lock_dir)
        or not os.path.isdir(lock_dir)
        or any(
            os.path.islink(os.path.join(lock_dir, name))
            for name in ("pid", "token", "owner-start-ms")
        )
    ):
        return False
    inherited_path = os.environ.get(INSTALL_LOCK_ENV, "")
    if not inherited_path or os.path.normcase(os.path.abspath(inherited_path)) != os.path.normcase(
        os.path.abspath(lock_dir)
    ):
        return False
    inherited_token = os.environ.get(INSTALL_LOCK_TOKEN_ENV, "")
    token = read_lock_token(lock_dir)
    owner_pid = read_lock_pid(lock_dir)
    if owner_pid is None:
        return False
    start_value = os.environ.get(INSTALL_LOCK_OWNER_START_ENV, "")
    legacy_owner = os.name != "nt" and not inherited_token and token is None
    if not legacy_owner and (not inherited_token or token is None or not start_value.isdigit()):
        return False
    if not legacy_owner and not secrets.compare_digest(inherited_token, token or ""):
        return False
    stored_start = _read_lock_evidence(lock_dir, "owner-start-ms", 32)
    if not legacy_owner and stored_start != start_value:
        return False
    try:
        parent = read_process_ancestor_birth(os.getpid(), owner_pid)
        valid_parent = parent is not None and (
            legacy_owner or parent.created_at_ms == int(start_value)
        )
    except (OSError, SoAIError):
        valid_parent = False
    return valid_parent


def publish_install_lock_environment(lock: InstallDirectoryLock) -> None:
    os.environ.update(build_install_lock_environment(lock.path))


def build_install_lock_environment(lock_dir: str) -> dict[str, str]:
    token = read_lock_token(lock_dir)
    if token is None or read_lock_pid(lock_dir) != os.getpid():
        raise StateError("The invoking process does not own the installation lock.")
    return {
        INSTALL_LOCK_ENV: lock_dir,
        INSTALL_LOCK_TOKEN_ENV: token,
        INSTALL_LOCK_OWNER_START_ENV: str(read_process_birth(os.getpid()).created_at_ms),
    }


@contextmanager
def guard_windows_installer_gate(*, inherited: bool = False) -> Generator[None]:
    if (
        os.name == "nt"
        and not inherited
        and any(
            os.environ.get(name, "")
            for name in (INSTALL_LOCK_ENV, INSTALL_LOCK_TOKEN_ENV, INSTALL_LOCK_OWNER_START_ENV)
        )
    ):
        raise StateError("Installation ownership inheritance is invalid; retry from its owner.")
    mutex_handle: int | None = None
    if os.name == "nt":
        kernel = load_kernel32()
        if inherited:
            open_mutex = kernel.OpenMutexW
            open_mutex.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
            open_mutex.restype = wintypes.HANDLE
            handle = open_mutex(0x00100000, False, "Global\\SoAI.WindowsInstaller.V1")
            if not handle:
                raise StateError("The verified parent installer gate is missing.")
        else:
            create_mutex = kernel.CreateMutexW
            create_mutex.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
            create_mutex.restype = wintypes.HANDLE
            handle = create_mutex(None, False, "Global\\SoAI.WindowsInstaller.V1")
            error_code = last_windows_error()
            if not handle:
                raise StateError(
                    "Cannot open the Windows installer admission gate.",
                    details={"windows_error": error_code},
                )
            if error_code == 183:
                close_windows_handle(int(handle))
                raise ConflictError("Another SoAI installer or repair operation is active.")
        mutex_handle = int(handle)
    try:
        yield
    finally:
        if mutex_handle is not None:
            close_windows_handle(mutex_handle)
