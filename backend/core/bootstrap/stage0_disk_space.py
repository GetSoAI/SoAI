"""SoAI - Disk admission before Python dependencies are available [backend/core/bootstrap/stage0_disk_space.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
from collections.abc import Sequence

from core.bootstrap.launcher_config import detect_config_path
from core.bootstrap.offline_mode import read_yaml_integer_key
from core.config.byte_sizes import MIB_BYTES
from core.filesystem.path_coercion import normalize_filesystem_path
from core.hardware.constants import DEFAULT_DISK_FREE_SPACE_TOLERANCE_MB
from core.hardware.disk_space_validation import require_disk_space_available
from core.hardware.disk_usage import read_disk_usage_with_parent_fallback

__all__ = ("require_stage0_disk_space",)

_TOLERANCE_SETTING = "SYSTEM.HARDWARE.DISK_FREE_SPACE_TOLERANCE_MB"


def require_stage0_disk_space(
    allocations: Sequence[tuple[str, int]], *, repo_root_path: str, operation: str
) -> None:
    configured_margin = read_yaml_integer_key(
        detect_config_path(repo_root_path), key=_TOLERANCE_SETTING
    )
    tolerance_mib = (
        DEFAULT_DISK_FREE_SPACE_TOLERANCE_MB if configured_margin is None else configured_margin
    )
    volumes: dict[int, tuple[str, int, int]] = {}
    for path, required_bytes in allocations:
        usage = read_disk_usage_with_parent_fallback(path)
        check_path = usage.disk_usage_path
        device = os.stat(normalize_filesystem_path(check_path)).st_dev
        _, available, required = volumes.get(device, (check_path, usage.free_bytes, 0))
        volumes[device] = (check_path, min(usage.free_bytes, available), required + required_bytes)
    for path, available, required in volumes.values():
        require_disk_space_available(
            check_path=path,
            available_bytes=available,
            required_bytes=required,
            tolerance_bytes=tolerance_mib * MIB_BYTES,
            operation=operation,
        )
