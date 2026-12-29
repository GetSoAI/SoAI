"""SoAI - Trusted local paths for offline maintenance [backend/core/filesystem/local_file_trust.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import errno
import os
import stat
import struct
import sys
from contextlib import ExitStack

from core.errors.exceptions import SecurityError
from core.files.mount_points import resolve_filesystem_type
from core.files.secure_open_flags import secure_read_only_open_flags
from core.files.windows_managed_path_handles import retain_windows_path_ancestors
from core.files.windows_reparse_points import is_windows_reparse_point
from core.filesystem.descriptor_io import open_descriptor
from core.filesystem.path_coercion import normalize_filesystem_path
from core.filesystem.windows_access_control import require_protected_windows_write_access
from core.filesystem.windows_remote_paths import is_windows_remote_or_unmapped_path


def _require_local_storage(path: str) -> None:
    if os.name == "nt":
        if is_windows_remote_or_unmapped_path(path, require_local_identity=True):
            raise SecurityError(
                "Offline maintenance requires local storage, not a remote or unmapped drive."
            )
        return
    filesystem = resolve_filesystem_type(path)
    if filesystem not in {
        "ext2",
        "ext3",
        "ext4",
        "xfs",
        "btrfs",
        "zfs",
        "tmpfs",
        "overlay",
        "apfs",
        "hfs",
        "hfsplus",
        "ntfs",
        "vfat",
        "exfat",
    }:
        raise SecurityError(
            "Offline maintenance requires verifiable local storage; move the database to protected local storage."
        )


def _require_trusted_linux_acl(descriptor: int) -> None:
    if sys.platform != "linux":
        return
    try:
        payload = os.getxattr(descriptor, "system.posix_acl_access")
    except OSError as exception:
        if exception.errno in {errno.ENODATA, errno.ENOTSUP}:
            return
        raise
    if len(payload) < 4 or payload[:4] != b"\x02\x00\x00\x00" or (len(payload) - 4) % 8:
        raise SecurityError("Offline maintenance path has an unverifiable access control list.")
    for tag, permissions, identity in struct.iter_unpack("<HHI", payload[4:]):
        if tag not in {1, 2, 4, 8, 16, 32} or permissions & ~7:
            raise SecurityError("Offline maintenance path has an unverifiable access control list.")
        untrusted_writer = permissions & 2 and (
            (tag == 2 and identity not in {0, os.geteuid()}) or (tag == 8 and identity != 0)
        )
        if untrusted_writer:
            raise SecurityError(
                "Offline maintenance path grants write access to another user. Correct its permissions first."
            )


def retain_trusted_local_path(
    path: str, resources: ExitStack, *, allow_windows_leaf_rename: bool = False
) -> None:
    if not path or path.startswith("file:") or path == ":memory:":
        raise SecurityError("Offline maintenance requires a concrete local filesystem path.")
    absolute_path = os.path.abspath(path)
    _require_local_storage(absolute_path)
    current = absolute_path
    nearest_existing = True
    while True:
        filesystem_path = normalize_filesystem_path(current)
        if os.path.lexists(filesystem_path):
            information = os.stat(filesystem_path, follow_symlinks=False)
            directory = stat.S_ISDIR(information.st_mode)
            if os.path.islink(filesystem_path) or is_windows_reparse_point(information):
                raise SecurityError(
                    "Offline maintenance paths must not contain links or reparse points."
                )
            if not directory and (
                current != absolute_path or not stat.S_ISREG(information.st_mode)
            ):
                raise SecurityError(
                    "Offline maintenance paths must use regular files and directories."
                )
            if not directory and information.st_nlink != 1:
                raise SecurityError("Offline maintenance files must not have multiple hard links.")
            if os.name == "nt":
                require_protected_windows_write_access(
                    current,
                    ancestor=not nearest_existing
                    and current not in {absolute_path, os.path.dirname(absolute_path)},
                )
            else:
                if information.st_uid not in {0, os.geteuid()}:
                    raise SecurityError("Offline maintenance path has an untrusted owner.")
                sticky_ancestor = (
                    directory and not nearest_existing and bool(information.st_mode & stat.S_ISVTX)
                )
                group_writable = (
                    bool(information.st_mode & stat.S_IWGRP) and information.st_gid != 0
                )
                if not sticky_ancestor and (group_writable or information.st_mode & stat.S_IWOTH):
                    raise SecurityError(
                        "Offline maintenance path is writable by another user. Correct its permissions first."
                    )
                descriptor = open_descriptor(
                    current, secure_read_only_open_flags(directory=directory)
                )
                resources.callback(os.close, descriptor)
                retained = os.fstat(descriptor)
                if (retained.st_dev, retained.st_ino) != (information.st_dev, information.st_ino):
                    raise SecurityError("Offline maintenance path changed while it was retained.")
                if not sticky_ancestor and information.st_mode & stat.S_IWGRP:
                    _require_trusted_linux_acl(descriptor)
            nearest_existing = False
        parent = os.path.dirname(current)
        if parent == current:
            break
        current = parent
    if os.name == "nt":
        directory_path = (
            absolute_path
            if os.path.isdir(absolute_path) and not allow_windows_leaf_rename
            else os.path.dirname(absolute_path)
        )
        retain_windows_path_ancestors(directory_path, resources)


__all__ = ("retain_trusted_local_path",)
