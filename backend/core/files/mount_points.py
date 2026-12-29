"""SoAI - Mount point resolution helpers [backend/core/files/mount_points.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os

from core.errors.exceptions import ProcessError, ValidationError
from core.filesystem.open_files import open_binary
from core.filesystem.path_coercion import coerce_path
from core.platform.os import is_linux, is_macos
from core.system.commands import run_argv_capture
from core.timing.constants import CONTROL_TIMEOUT_SEC

__all__ = (
    "decode_escaped_path",
    "resolve_mount_point_for_path",
    "resolve_mount_device_for_path",
    "resolve_mount_points",
    "resolve_filesystem_type",
)

_PROC_MOUNTINFO_PATH = "/proc/self/mountinfo"


def _read_mount_information(mountinfo_path: str) -> list[str]:
    path = coerce_path(mountinfo_path)
    try:
        with open_binary(path) as handle:
            lines = os.fsdecode(handle.read()).split("\n")
    except OSError as exception:
        raise ProcessError(
            "Failed to read mount information.",
            operation="core.files.mount_points.read",
            details={"mountinfo_path": path},
        ) from exception
    return lines


def _mount_devices(mountinfo_path: str) -> list[tuple[str, str]]:
    mount_devices: list[tuple[str, str]] = []
    for raw_line in _read_mount_information(mountinfo_path):
        fields = raw_line.split(" ")
        if len(fields) < 5:
            continue
        mount_point = decode_escaped_path(fields[4])
        if mount_point:
            mount_devices.append((mount_point, fields[2]))
    return mount_devices


def resolve_mount_points(mountinfo_path: str = _PROC_MOUNTINFO_PATH) -> tuple[str, ...]:
    return tuple(mount_point for mount_point, _device in _mount_devices(mountinfo_path))


def resolve_mount_device_for_path(candidate_path: str, *, mountinfo_path: str) -> str:
    target = os.path.abspath(candidate_path)
    matching_mounts = [
        (mount_point, device)
        for mount_point, device in _mount_devices(mountinfo_path)
        if _path_contains(mount_point, target)
    ]
    if not matching_mounts:
        raise ValidationError("Local filesystem identity cannot be verified.")
    longest_mount = max(len(mount_point) for mount_point, _device in matching_mounts)
    devices = {
        device for mount_point, device in matching_mounts if len(mount_point) == longest_mount
    }
    if len(devices) != 1:
        raise ValidationError("Local filesystem identity is ambiguous.")
    return devices.pop()


def resolve_filesystem_type(
    candidate_path: str, *, mountinfo_path: str = _PROC_MOUNTINFO_PATH
) -> str:
    absolute_path = os.path.abspath(coerce_path(candidate_path))
    entries: list[tuple[str, str]] = []
    if is_linux():
        for line in _read_mount_information(mountinfo_path):
            mount, separator, filesystem = line.partition(" - ")
            fields = mount.split(" ")
            filesystem_fields = filesystem.split(" ")
            if separator and len(fields) >= 5 and filesystem_fields[0]:
                entries.append((decode_escaped_path(fields[4]), filesystem_fields[0]))
    elif is_macos():
        result = run_argv_capture(
            ["mount"], check=True, timeout=CONTROL_TIMEOUT_SEC, encoding="utf-8", errors="strict"
        )
        for line in result.stdout.splitlines():
            mount, separator, options = line.rpartition(" (")
            _, marker, mountpoint = mount.partition(" on ")
            filesystem = options.partition(",")[0].rstrip(")")
            if separator and marker and mountpoint and filesystem:
                entries.append((mountpoint, filesystem))
    matches = [entry for entry in entries if _path_contains(entry[0], absolute_path)]
    if not matches:
        raise ValidationError("Local filesystem identity cannot be verified.")
    return max(matches, key=lambda entry: len(entry[0]))[1]


def resolve_mount_point_for_path(
    candidate_path: str,
    *,
    mountinfo_path: str = _PROC_MOUNTINFO_PATH,
) -> str:
    absolute_path = os.path.realpath(os.path.abspath(coerce_path(candidate_path)))
    if not os.path.isabs(absolute_path):
        raise ValidationError("candidate_path must be an absolute path.")
    best_match: str | None = None
    for mount_point in resolve_mount_points(mountinfo_path):
        if not _path_contains(mount_point, absolute_path):
            continue
        if best_match is None or len(mount_point) > len(best_match):
            best_match = mount_point
    if best_match is None:
        raise ValidationError(f"No mount point found for path: {absolute_path}")
    return best_match


def _path_contains(base_path: str, candidate_path: str) -> bool:
    try:
        return os.path.commonpath([base_path, candidate_path]) == base_path
    except ValueError:
        return False


def decode_escaped_path(value: str) -> str:
    return (
        value.replace("\\040", " ")
        .replace("\\011", "\t")
        .replace("\\012", "\n")
        .replace("\\134", "\\")
    )
