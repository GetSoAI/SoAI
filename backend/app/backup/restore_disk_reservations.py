"""SoAI - Restore disk reservation policy [backend/app/backup/restore_disk_reservations.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.errors.exceptions import InsufficientDiskSpaceError, StateError, ValidationError
from core.hardware.disk_reservation_records import DiskSpaceReservationRequest

if TYPE_CHECKING:
    from core.hardware.protocols_storage import (
        DiskSpaceReservationLeaseProtocol,
        StorageManagerProtocol,
    )

__all__ = ("reserve_restore_disk_space",)

OPERATION = "application_restore.restore_backup"


def reserve_restore_disk_space(
    *,
    storage_manager: StorageManagerProtocol,
    backups_path: str,
    backup_id: str,
    backup_path: str,
    snapshot_required_bytes: int,
    write_required_bytes_by_path: dict[str, int],
) -> tuple[DiskSpaceReservationLeaseProtocol, DiskSpaceReservationLeaseProtocol | None]:
    snapshot_reservation = storage_manager.reserve_disk_space(
        path=backups_path,
        required_bytes=snapshot_required_bytes,
        operation=OPERATION,
        details={
            "purpose": "backup_restore_snapshot_path",
            "backup_id": backup_id,
            "backup_path": backup_path,
            "required_bytes": snapshot_required_bytes,
        },
    )
    write_requests = tuple(
        DiskSpaceReservationRequest(
            path=destination_path,
            required_bytes=required_bytes,
            operation=OPERATION,
            details={
                "purpose": "backup_restore_destination_volume",
                "backup_id": backup_id,
                "backup_path": backup_path,
                "required_bytes": required_bytes,
            },
        )
        for destination_path, required_bytes in sorted(write_required_bytes_by_path.items())
        if required_bytes > 0
    )
    if not write_requests:
        return snapshot_reservation, None
    try:
        restore_reservation = storage_manager.reserve_many_disk_spaces(requests=write_requests)
    except (InsufficientDiskSpaceError, StateError, ValidationError):
        snapshot_reservation.release()
        raise
    return snapshot_reservation, restore_reservation
