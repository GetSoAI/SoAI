"""SoAI - Storage manager for disk space validation [backend/hardware/storage/manager.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
from collections.abc import Iterable
from typing import override

from core.config.byte_sizes import require_config_mib_to_bytes
from core.config.layout import STATE_DOTTED_KEYS
from core.config.numeric import coerce_positive_float
from core.errors.exceptions import StateError, ValidationError
from core.hardware.disk_reservation_ledger import DiskSpaceReservationLedger
from core.hardware.disk_reservation_operations import DiskReservationBackedStorage
from core.hardware.disk_reservation_records import ManagedDiskHeadroom
from core.hardware.disk_usage import read_disk_usage_with_parent_fallback
from core.hardware.protocols_storage import (
    DiskSpaceSnapshotProtocol,
)
from core.timing.constants import CONTROL_TIMEOUT_SEC
from hardware.storage.dependencies import StorageManagerDependencies
from hardware.storage.path_resolution import resolve_mount_point
from hardware.storage.snapshot import DiskSpaceSnapshot

__all__ = ("StorageManager",)

MODELS_PATH_KEY = "MODELS.MANAGER.PATHS.MODELS"
PLUGINS_PATH_KEY = "PLUGINS.PATHS.PLUGINS"
DISK_RESERVATION_LEDGER_FILENAME = "disk_space_reservations_v1.json"
DISK_RESERVATION_LOCK_FILENAME = "disk_space_reservations_v1.lock"


def _build_reservation_ledger(deps: StorageManagerDependencies) -> DiskSpaceReservationLedger:
    locks_dir = deps.files.resolve_path(deps.config.require_str("SYSTEM.PATHS.LOCKS"))
    return DiskSpaceReservationLedger(
        ledger_path=os.path.join(locks_dir, DISK_RESERVATION_LEDGER_FILENAME),
        lock_path=os.path.join(locks_dir, DISK_RESERVATION_LOCK_FILENAME),
        lock_timeout_sec=coerce_positive_float(
            deps.config.get(
                "SYSTEM.HARDWARE.DISK_RESERVATION_LOCK_TIMEOUT_SEC",
                CONTROL_TIMEOUT_SEC,
            ),
            default=CONTROL_TIMEOUT_SEC,
            minimum=0.1,
            label="SYSTEM.HARDWARE.DISK_RESERVATION_LOCK_TIMEOUT_SEC",
        ),
        tolerance_bytes=require_config_mib_to_bytes(
            deps.config.get("SYSTEM.HARDWARE.DISK_FREE_SPACE_TOLERANCE_MB"),
            field="SYSTEM.HARDWARE.DISK_FREE_SPACE_TOLERANCE_MB",
            allow_zero=True,
            build_error=ValidationError,
        ),
    )


class StorageManager(DiskReservationBackedStorage):
    def __init__(self, deps: StorageManagerDependencies) -> None:
        super().__init__(
            base_dir=os.path.abspath(deps.base_dir),
            reservation_ledger=_build_reservation_ledger(deps),
        )
        self._deps = deps

    def _resolve_storage_paths(self, dotted_keys: Iterable[str]) -> tuple[str, ...]:
        configured_paths = (self._deps.config.get_str(key) for key in sorted(dotted_keys))
        return tuple(
            os.path.abspath(self._deps.files.resolve_path(path))
            for path in configured_paths
            if path and path != ":memory:" and not path.startswith("file:")
        )

    @override
    def _installation_storage_paths(self) -> tuple[str, ...]:
        state_paths = self._resolve_storage_paths(
            (STATE_DOTTED_KEYS | {PLUGINS_PATH_KEY}) - {MODELS_PATH_KEY}
        )
        return tuple(dict.fromkeys((os.path.abspath(self._deps.base_dir), *state_paths)))

    def _managed_storage_paths(self, model_paths: tuple[str, ...]) -> tuple[str, ...]:
        return tuple(
            dict.fromkeys(
                (
                    *self._installation_storage_paths(),
                    *self._resolve_storage_paths((MODELS_PATH_KEY,)),
                    *model_paths,
                )
            )
        )

    def inspect_managed_disk_headroom(self, model_paths: tuple[str, ...]) -> ManagedDiskHeadroom:
        paths = self._managed_storage_paths(model_paths)
        installation_paths = frozenset(self._installation_storage_paths())
        unavailable_paths: list[str] = []
        volumes = self._reservation_ledger.inspect_headroom(
            paths, on_unavailable=unavailable_paths.append
        )
        return ManagedDiskHeadroom(
            paths,
            volumes,
            tuple(unavailable_paths),
            frozenset(
                volume.target.mount_key
                for volume in volumes
                if volume.target.check_path in installation_paths
            ),
        )

    def is_current_managed_disk_headroom(
        self, inspection: ManagedDiskHeadroom, model_paths: tuple[str, ...]
    ) -> bool:
        return inspection.configured_paths == self._managed_storage_paths(model_paths)

    @override
    def snapshot_disk_space(self, path: str) -> DiskSpaceSnapshotProtocol:
        if not path.strip():
            raise ValidationError("path is required to snapshot disk space.")
        normalized = os.path.abspath(path)
        usage_path = normalized
        try:
            disk_usage = read_disk_usage_with_parent_fallback(normalized)
            usage_path = disk_usage.disk_usage_path
        except OSError as exception:
            raise StateError(
                f"Failed to read disk usage for '{normalized}'.",
                details={"path": normalized, "disk_usage_path": usage_path},
                cause=exception,
            ) from exception
        return DiskSpaceSnapshot(
            check_path=normalized,
            mount_point=resolve_mount_point(normalized),
            total_bytes=disk_usage.total_bytes,
            free_bytes=disk_usage.free_bytes,
            used_bytes=disk_usage.used_bytes,
        )
