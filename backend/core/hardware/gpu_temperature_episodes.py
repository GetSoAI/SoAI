"""SoAI - Ordered GPU temperature episode qualification [backend/core/hardware/gpu_temperature_episodes.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum

__all__ = (
    "GPUTemperatureSample",
    "GPUTemperatureTransition",
    "GPUTemperatureEpisodes",
    "GPUTemperaturePersistenceOutcome",
)


class GPUTemperaturePersistenceOutcome(str, Enum):
    RETIRED = "retired"
    OBSERVED = "observed"
    SETTLED = "settled"


@dataclass(frozen=True, slots=True)
class GPUTemperatureSample:
    device_id: str
    label: str
    temperature: float | None
    observed_at_ms: int | None
    fresh: bool


@dataclass(frozen=True, slots=True)
class GPUTemperatureTransition:
    device_id: str
    label: str
    sequence: int
    temperature: float | None


@dataclass(slots=True)
class _DeviceEpisode:
    open: bool = False
    notification_settled: bool = False
    cooling_confirmed: bool = False
    last_observed_at_ms: int | None = None
    last_acquired: float | None = None
    cooling_started: float | None = None
    cooling_qualified: GPUTemperatureTransition | None = None
    hot: GPUTemperatureTransition | None = None
    cooling: GPUTemperatureTransition | None = None
    cooling_in_flight: bool = False
    reheat: GPUTemperatureTransition | None = None


class GPUTemperatureEpisodes:
    def __init__(self) -> None:
        self._sequence = 0
        self._devices: dict[str, _DeviceEpisode] = {}

    def observe(
        self,
        samples: tuple[GPUTemperatureSample, ...],
        *,
        sequence: int,
        acquired_monotonic: float,
        maximum_gap_seconds: float,
    ) -> None:
        if sequence <= self._sequence:
            return
        if self._sequence and sequence > self._sequence + 1:
            for state in self._devices.values():
                self._interrupt_cooling(state)
        self._sequence = sequence
        present = {sample.device_id for sample in samples}
        for device_id, state in self._devices.items():
            if device_id not in present:
                self._interrupt_cooling(state)
        for sample in samples:
            if sample.device_id not in self._devices:
                self._devices[sample.device_id] = _DeviceEpisode()
            state = self._devices[sample.device_id]
            temperature = sample.temperature
            if (
                not sample.fresh
                or temperature is None
                or not math.isfinite(temperature)
                or sample.observed_at_ms is None
            ):
                self._interrupt_cooling(state)
                continue
            if (
                state.last_acquired is None
                or acquired_monotonic - state.last_acquired > maximum_gap_seconds
                or acquired_monotonic < state.last_acquired
                or (
                    state.last_observed_at_ms is not None
                    and abs(sample.observed_at_ms - state.last_observed_at_ms)
                    > maximum_gap_seconds * 1000.0
                )
            ):
                self._interrupt_cooling(state)
            state.last_acquired = acquired_monotonic
            state.last_observed_at_ms = sample.observed_at_ms
            if temperature >= 100.0:
                self._interrupt_cooling(state)
                state.cooling_confirmed = False
                transition = GPUTemperatureTransition(
                    sample.device_id, sample.label, sequence, temperature
                )
                if state.cooling_in_flight:
                    if state.reheat is None:
                        state.reheat = transition
                elif not state.open or (state.hot is None and not state.notification_settled):
                    state.open = True
                    state.notification_settled = False
                    state.hot = transition
            elif temperature < 95.0 and not state.cooling_confirmed:
                if state.cooling_started is None:
                    state.cooling_started = acquired_monotonic
                if acquired_monotonic - state.cooling_started >= 60.0:
                    state.cooling_qualified = GPUTemperatureTransition(
                        sample.device_id, sample.label, sequence, None
                    )
                    if state.hot is None and not state.cooling_in_flight:
                        state.cooling = state.cooling_qualified
            else:
                self._interrupt_cooling(state)

    def has_pending(self) -> bool:
        return any(
            state.hot is not None or (state.cooling is not None and not state.cooling_in_flight)
            for state in self._devices.values()
        )

    def pending(self) -> tuple[GPUTemperatureTransition, ...]:
        transitions: list[GPUTemperatureTransition] = []
        for state in self._devices.values():
            if state.hot is not None:
                transitions.append(state.hot)
            elif state.cooling is not None and not state.cooling_in_flight:
                state.cooling_in_flight = True
                transitions.append(state.cooling)
        return tuple(sorted(transitions, key=lambda transition: transition.sequence))

    def settle(
        self,
        transition: GPUTemperatureTransition,
        *,
        committed: bool,
        notification_settled: bool = True,
    ) -> None:
        state = self._devices[transition.device_id]
        if transition.temperature is not None:
            if committed and state.hot == transition:
                state.hot = None
                state.notification_settled = notification_settled
                state.cooling = state.cooling_qualified
            return
        state.cooling_in_flight = False
        if not committed:
            state.cooling = state.cooling_qualified
            state.reheat = None
            return
        state.open = state.reheat is not None
        state.notification_settled = False
        state.hot = state.reheat
        state.reheat = None
        state.cooling = None
        if state.hot is None:
            state.cooling_qualified = None
            state.cooling_started = None
            state.cooling_confirmed = True

    @staticmethod
    def _interrupt_cooling(state: _DeviceEpisode) -> None:
        state.cooling_started = None
        state.cooling_qualified = None
        state.last_acquired = None
        if not state.cooling_in_flight:
            state.cooling = None
