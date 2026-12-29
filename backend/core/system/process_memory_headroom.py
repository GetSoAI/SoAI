"""SoAI - Effective memory headroom for native child processes [backend/core/system/process_memory_headroom.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os

from psutil import virtual_memory

from core.errors.exceptions import ProcessError
from core.files.mount_points import decode_escaped_path
from core.filesystem.open_files import open_binary
from core.platform.os import is_linux

__all__ = ("available_process_memory_bytes",)


def _read_kernel_value(path: str, *, contains_paths: bool = False) -> str | None:
    try:
        with open_binary(path) as stream:
            value = stream.read()
        return os.fsdecode(value) if contains_paths else value.decode("ascii").strip()
    except FileNotFoundError:
        return None
    except (OSError, UnicodeError) as exception:
        raise ProcessError("The process memory accounting could not be read.") from exception


def _cgroup_headroom(available: int) -> int:
    groups = _read_kernel_value("/proc/self/cgroup", contains_paths=True)
    mounts = _read_kernel_value("/proc/self/mountinfo", contains_paths=True)
    if groups is None or mounts is None:
        raise ProcessError("The process memory hierarchy could not be determined.")
    memberships: dict[str, str] = {}
    for line in groups.split("\n"):
        hierarchy, separator, membership = line.partition(":")
        controllers, group_separator, location = membership.partition(":")
        if separator and group_separator:
            if hierarchy == "0" and not controllers:
                memberships["cgroup2"] = location
            elif "memory" in controllers.split(","):
                memberships["cgroup"] = location
    for line in mounts.split("\n"):
        mount, separator, filesystem = line.partition(" - ")
        mount_fields = mount.split(" ")
        filesystem_fields = filesystem.split(" ")
        if not separator or len(mount_fields) < 5 or len(filesystem_fields) < 3:
            continue
        filesystem_type = filesystem_fields[0]
        mounted_membership = memberships.get(filesystem_type)
        if mounted_membership is None or (
            filesystem_type == "cgroup" and "memory" not in filesystem_fields[2].split(",")
        ):
            continue
        root = decode_escaped_path(mount_fields[3])
        mount_point = decode_escaped_path(mount_fields[4])
        if mounted_membership == "/":
            group = mount_point
        elif os.path.commonpath((root, mounted_membership)) == root:
            group = os.path.normpath(
                os.path.join(mount_point, os.path.relpath(mounted_membership, root))
            )
        else:
            continue
        maximum_name, usage_name = (
            ("memory.max", "memory.current")
            if filesystem_type == "cgroup2"
            else ("memory.limit_in_bytes", "memory.usage_in_bytes")
        )
        available = _read_cgroup_ancestors(group, mount_point, maximum_name, usage_name, available)
    return available


def _read_cgroup_ancestors(
    group: str, mount_point: str, maximum_name: str, usage_name: str, available: int
) -> int:
    while True:
        maximum = _read_kernel_value(os.path.join(group, maximum_name))
        if maximum is not None and maximum != "max":
            usage = _read_kernel_value(os.path.join(group, usage_name))
            if usage is None or not maximum.isdecimal() or not usage.isdecimal():
                raise ProcessError("The process memory hierarchy returned invalid limits.")
            available = min(available, max(0, int(maximum) - int(usage)))
        if group == mount_point:
            return available
        group = os.path.dirname(group)


def available_process_memory_bytes() -> int:
    available = virtual_memory().available
    return _cgroup_headroom(available) if is_linux() else available
