"""SoAI - Stable filesystem entry identity [backend/core/files/file_identity.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
import stat
import sys
from dataclasses import dataclass, field, replace

from core.errors.exceptions import StateError, ValidationError
from core.platform.os import is_windows
from core.types.json import JSONDict, JSONValue, is_json_dict
from core.validation.record_fields import require_int

__all__ = ("FileIdentity",)


def _require_windows_birthtime_ns(value: os.stat_result) -> int:
    if sys.platform != "win32":
        raise StateError("Windows file identity was requested on a non-Windows platform.")
    try:
        birthtime_ns = int(value.st_birthtime_ns)
    except (AttributeError, TypeError, ValueError) as exception:
        raise StateError("Windows file identity is missing a valid birth timestamp.") from exception
    if birthtime_ns <= 0:
        raise StateError("Windows file identity has an invalid birth timestamp.")
    return birthtime_ns


@dataclass(frozen=True, slots=True)
class FileIdentity:
    device: int
    inode: int
    mode: int
    size: int
    modified_ns: int
    identity_timestamp_ns: int
    observed_ctime_ns: int = field(compare=False, hash=False)

    def to_dict(self) -> JSONDict:
        return {
            "device": self.device,
            "inode": self.inode,
            "mode": self.mode,
            "size": self.size,
            "modified_ns": self.modified_ns,
            "identity_timestamp_ns": self.identity_timestamp_ns,
            "observed_ctime_ns": self.observed_ctime_ns,
        }

    @classmethod
    def from_dict(cls, value: JSONValue) -> FileIdentity:
        if not is_json_dict(value) or set(value) != {
            "device",
            "inode",
            "mode",
            "size",
            "modified_ns",
            "identity_timestamp_ns",
            "observed_ctime_ns",
        }:
            raise ValidationError("File identity fields are invalid.")
        return cls(
            device=require_int(value["device"], label="device", build_error=ValidationError),
            inode=require_int(value["inode"], label="inode", build_error=ValidationError),
            mode=require_int(value["mode"], label="mode", build_error=ValidationError),
            size=require_int(value["size"], label="size", build_error=ValidationError),
            modified_ns=require_int(
                value["modified_ns"], label="modified_ns", build_error=ValidationError
            ),
            identity_timestamp_ns=require_int(
                value["identity_timestamp_ns"],
                label="identity_timestamp_ns",
                build_error=ValidationError,
            ),
            observed_ctime_ns=require_int(
                value["observed_ctime_ns"],
                label="observed_ctime_ns",
                build_error=ValidationError,
            ),
        )

    @classmethod
    def from_stat(cls, value: os.stat_result) -> FileIdentity:
        identity_timestamp_ns = int(value.st_ctime_ns)
        if is_windows():
            identity_timestamp_ns = _require_windows_birthtime_ns(value)
        return cls(
            device=int(value.st_dev),
            inode=int(value.st_ino),
            mode=int(value.st_mode),
            size=int(value.st_size),
            modified_ns=int(value.st_mtime_ns),
            identity_timestamp_ns=identity_timestamp_ns,
            observed_ctime_ns=int(value.st_ctime_ns),
        )

    def is_settled_at(self, timestamp_ns: int) -> bool:
        return (
            not is_windows()
            and timestamp_ns - max(self.modified_ns, self.observed_ctime_ns) >= 1_000_000_000
        )

    def matches_file_object(self, other: FileIdentity) -> bool:
        return (
            self.device == other.device
            and self.inode == other.inode
            and self.mode == other.mode
            and (not is_windows() or self.identity_timestamp_ns == other.identity_timestamp_ns)
        )

    def matches_renamed_file(self, source: FileIdentity) -> bool:
        return (
            self.device == source.device
            and self.inode == source.inode
            and self.mode == source.mode
            and self.size == source.size
            and self.modified_ns == source.modified_ns
        )

    def matches_descriptor_snapshot(self, other: FileIdentity) -> bool:
        return self == other and self.observed_ctime_ns == other.observed_ctime_ns

    def matches_path_snapshot(self, descriptor: FileIdentity) -> bool:
        if is_windows() and self.is_regular_file and descriptor.is_regular_file:
            execute_bits = stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH
            return replace(self, mode=self.mode & ~execute_bits) == descriptor
        return self.matches_descriptor_snapshot(descriptor)

    @property
    def is_directory(self) -> bool:
        return stat.S_ISDIR(self.mode)

    @property
    def is_regular_file(self) -> bool:
        return stat.S_ISREG(self.mode)

    @property
    def is_symlink(self) -> bool:
        return stat.S_ISLNK(self.mode)
