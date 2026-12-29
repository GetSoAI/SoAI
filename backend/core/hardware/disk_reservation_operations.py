"""SoAI - Disk reservation operation primitives [backend/core/hardware/disk_reservation_operations.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, override

from core.hardware.disk_reservation_ledger import DiskSpaceReservationLedger
from core.hardware.disk_reservation_records import (
    DiskReservationHeadroom,
    DiskSpaceReservationRequest,
)
from core.hardware.protocols_storage import (
    DiskSpaceReservationLeaseProtocol,
    StorageManagerProtocol,
)
from core.hardware.storage_space_episodes import is_storage_space_low
from core.types.json import JSONValue

if TYPE_CHECKING:
    from core.concurrency.deadlines import MonotonicDeadline

__all__ = (
    "DiskReservationBackedStorage",
    "reserve_disk_space_for_path",
    "reserve_install_volume_disk_space",
    "reserve_many_disk_spaces_with_ledger",
)


class DiskReservationBackedStorage(StorageManagerProtocol):
    def __init__(
        self,
        *,
        base_dir: str,
        reservation_ledger: DiskSpaceReservationLedger,
    ) -> None:
        self.base_dir = base_dir
        self._reservation_ledger = reservation_ledger

    @override
    def inspect_disk_headroom(self, paths: Sequence[str]) -> tuple[DiskReservationHeadroom, ...]:
        return self._reservation_ledger.inspect_headroom(paths)

    def _installation_storage_paths(self) -> tuple[str, ...]:
        return (self.base_dir,)

    @override
    def is_installation_space_low(self) -> bool:
        return any(
            is_storage_space_low(headroom)
            for headroom in self.inspect_disk_headroom(self._installation_storage_paths())
        )

    @override
    def reserve_disk_space(
        self,
        *,
        path: str,
        required_bytes: int,
        operation: str,
        details: Mapping[str, JSONValue] | None = None,
    ) -> DiskSpaceReservationLeaseProtocol:
        return reserve_disk_space_for_path(
            self._reservation_ledger,
            path=path,
            required_bytes=required_bytes,
            operation=operation,
            details=details,
        )

    @override
    def reserve_many_disk_spaces(
        self,
        *,
        requests: Sequence[DiskSpaceReservationRequest],
        deadline: MonotonicDeadline | None = None,
    ) -> DiskSpaceReservationLeaseProtocol:
        return reserve_many_disk_spaces_with_ledger(
            self._reservation_ledger,
            requests=requests,
            deadline=deadline,
        )

    @override
    def reserve_disk_space_for_install_volume(
        self,
        *,
        required_bytes: int,
        operation: str,
        details: Mapping[str, JSONValue] | None = None,
    ) -> DiskSpaceReservationLeaseProtocol:
        return reserve_install_volume_disk_space(
            self,
            base_dir=self.base_dir,
            required_bytes=required_bytes,
            operation=operation,
            details=details,
        )


def reserve_disk_space_for_path(
    ledger: DiskSpaceReservationLedger,
    *,
    path: str,
    required_bytes: int,
    operation: str,
    details: Mapping[str, JSONValue] | None,
) -> DiskSpaceReservationLeaseProtocol:
    return ledger.reserve(
        DiskSpaceReservationRequest(
            path=path,
            required_bytes=required_bytes,
            operation=operation,
            details=details,
        ),
    )


def reserve_many_disk_spaces_with_ledger(
    ledger: DiskSpaceReservationLedger,
    *,
    requests: Sequence[DiskSpaceReservationRequest],
    deadline: MonotonicDeadline | None = None,
) -> DiskSpaceReservationLeaseProtocol:
    return ledger.reserve_many(requests, deadline=deadline)


def reserve_install_volume_disk_space(
    storage_manager: StorageManagerProtocol,
    *,
    base_dir: str,
    required_bytes: int,
    operation: str,
    details: Mapping[str, JSONValue] | None,
) -> DiskSpaceReservationLeaseProtocol:
    return storage_manager.reserve_disk_space(
        path=base_dir,
        required_bytes=required_bytes,
        operation=operation,
        details=details,
    )
