"""SoAI - Sustained low disk space episodes per volume [backend/core/hardware/storage_space_episodes.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import IntEnum

from core.config.byte_sizes import GIB_BYTES
from core.hardware.disk_reservation_records import DiskReservationHeadroom

__all__ = (
    "StorageSpaceEpisodes",
    "StorageSpaceStage",
    "StorageSpaceTransition",
    "is_storage_space_low",
)

LOW_SPACE_MAXIMUM_BYTES = 10 * GIB_BYTES
LOW_SPACE_MINIMUM_BYTES = 2 * GIB_BYTES
LOW_SPACE_VOLUME_FRACTION = 0.05
LOW_SPACE_CLEAR_RATIO = 1.5
LOW_SPACE_ENTER_SECONDS = 60.0
LOW_SPACE_CLEAR_SECONDS = 300.0


class StorageSpaceStage(IntEnum):
    CLEAR = 0
    LOW = 1
    RESERVE = 2


@dataclass(frozen=True, slots=True)
class StorageSpaceTransition:
    headroom: DiskReservationHeadroom
    stage: StorageSpaceStage | None


@dataclass(slots=True)
class _VolumeEpisode:
    headroom: DiskReservationHeadroom
    stage: StorageSpaceStage = StorageSpaceStage.CLEAR
    durable_stage: StorageSpaceStage | None = None
    change_started: float | None = None


def _enter_bytes(headroom: DiskReservationHeadroom) -> int:
    volume_share = int(headroom.target.total_bytes * LOW_SPACE_VOLUME_FRACTION)
    return max(
        LOW_SPACE_MINIMUM_BYTES,
        min(LOW_SPACE_MAXIMUM_BYTES, volume_share),
        headroom.tolerance_bytes,
    )


def is_storage_space_low(headroom: DiskReservationHeadroom) -> bool:
    return headroom.available_bytes < _enter_bytes(headroom)


def _advance(state: _VolumeEpisode, acquired_monotonic: float) -> None:
    headroom = state.headroom
    if headroom.safety_deficit_bytes > 0:
        state.stage = StorageSpaceStage.RESERVE
        state.change_started = None
        return
    is_clear = state.stage is StorageSpaceStage.CLEAR
    is_changing = (
        is_storage_space_low(headroom)
        if is_clear
        else headroom.available_bytes >= _enter_bytes(headroom) * LOW_SPACE_CLEAR_RATIO
    )
    if not is_changing:
        state.change_started = None
        return
    if state.change_started is None:
        state.change_started = acquired_monotonic
    required_seconds = LOW_SPACE_ENTER_SECONDS if is_clear else LOW_SPACE_CLEAR_SECONDS
    if acquired_monotonic - state.change_started >= required_seconds:
        state.stage = StorageSpaceStage.LOW if is_clear else StorageSpaceStage.CLEAR
        state.change_started = None


class StorageSpaceEpisodes:
    def __init__(self) -> None:
        self._volumes: dict[str, _VolumeEpisode] = {}

    @property
    def low_volume_ids(self) -> frozenset[str]:
        return frozenset(
            volume_id
            for volume_id, state in self._volumes.items()
            if state.stage is not StorageSpaceStage.CLEAR
        )

    def observe(
        self, volumes: tuple[DiskReservationHeadroom, ...], *, acquired_monotonic: float
    ) -> None:
        observed = {headroom.target.mount_key: headroom for headroom in volumes}
        for volume_id, state in self._volumes.items():
            if volume_id not in observed:
                state.change_started = None
        for volume_id, headroom in observed.items():
            if volume_id not in self._volumes:
                self._volumes[volume_id] = _VolumeEpisode(headroom)
            state = self._volumes[volume_id]
            state.headroom = headroom
            _advance(state, acquired_monotonic)

    def interrupt(self) -> None:
        for state in self._volumes.values():
            state.change_started = None

    def pending(self) -> tuple[StorageSpaceTransition, ...]:
        return tuple(
            StorageSpaceTransition(
                state.headroom, None if state.durable_stage is None else state.stage
            )
            for state in self._volumes.values()
            if state.durable_stage is not state.stage
        )

    def settle(self, durable_stages: Mapping[str, StorageSpaceStage]) -> None:
        for volume_id, durable_stage in durable_stages.items():
            state = self._volumes[volume_id]
            if state.durable_stage is None:
                state.stage = max(state.stage, durable_stage)
            state.durable_stage = durable_stage
