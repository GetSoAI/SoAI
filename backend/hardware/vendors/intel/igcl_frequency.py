"""SoAI - Intel Windows physical core frequency ABI and configured range [backend/hardware/vendors/intel/igcl_frequency.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import ctypes
import math
from contextlib import contextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.errors.exceptions import StateError, ValidationError
from hardware.vendors.intel.igcl_core_overclock import read_igcl_core_overclock
from hardware.vendors.intel.igcl_windows import open_igcl_adapter, require_igcl_success

if TYPE_CHECKING:
    from collections.abc import Generator

    from hardware.vendors.intel.igcl_core_overclock import IgclCoreOverclock
    from hardware.vendors.intel.igcl_windows import IgclAdapter

__all__ = ("IgclCoreFrequency", "open_igcl_core_frequency", "read_igcl_core_clock")


class IgclFrequencyProperties(ctypes.Structure):
    _fields_ = (
        ("size", ctypes.c_uint32),
        ("version", ctypes.c_uint8),
        ("type", ctypes.c_int32),
        ("can_control", ctypes.c_uint8),
        ("minimum_mhz", ctypes.c_double),
        ("maximum_mhz", ctypes.c_double),
    )


class IgclFrequencyRange(ctypes.Structure):
    _fields_ = (
        ("size", ctypes.c_uint32),
        ("version", ctypes.c_uint8),
        ("minimum_mhz", ctypes.c_double),
        ("maximum_mhz", ctypes.c_double),
    )


class IgclFrequencyState(ctypes.Structure):
    _fields_ = (
        ("size", ctypes.c_uint32),
        ("version", ctypes.c_uint8),
        ("current_voltage", ctypes.c_double),
        ("request_mhz", ctypes.c_double),
        ("tdp_mhz", ctypes.c_double),
        ("efficient_mhz", ctypes.c_double),
        ("actual_mhz", ctypes.c_double),
        ("throttle_reasons", ctypes.c_uint32),
    )


@dataclass(frozen=True, slots=True)
class IgclCoreFrequency:
    library: ctypes.CDLL
    adapter: int
    domain: int
    minimum_mhz: float
    maximum_mhz: float
    writable: bool

    def overclock(self) -> IgclCoreOverclock | None:
        return read_igcl_core_overclock(self.library, self.adapter, self.maximum_mhz)

    def available_targets(self, minimum_mhz: float) -> tuple[int, ...]:
        values = {clock for clock in self.available_clocks() if clock >= minimum_mhz}
        overclock = self.overclock()
        if overclock is not None:
            values.update(
                overclock.reference + offset
                for offset in range(0, overclock.maximum + 1, overclock.step)
            )
        return tuple(sorted(values))

    def target_configuration(self, value: int, minimum_mhz: float) -> tuple[float, ...]:
        if value not in self.available_targets(minimum_mhz):
            raise ValidationError("The Intel driver does not offer the requested core clock.")
        limits = (minimum_mhz, min(float(value), self.maximum_mhz))
        overclock = self.overclock()
        if overclock is None:
            return limits
        return (*limits, max(0, value - overclock.reference))

    def read_configuration(self, *, with_overclock: bool) -> tuple[float, ...]:
        limits = self.read_range()
        self.require_range(limits)
        if not with_overclock:
            return limits
        overclock = self.overclock()
        if overclock is None:
            raise StateError("Intel configured core offset is unavailable.")
        return (*limits, overclock.read_offset())

    def require_configuration(self, values: tuple[float, ...]) -> None:
        if len(values) not in (2, 3):
            raise ValidationError(
                "Intel core configuration requires its complete native footprint."
            )
        self.require_range((values[0], values[1]))
        if len(values) == 3:
            overclock = self.overclock()
            if overclock is None:
                raise StateError("Intel configured core offset is unavailable.")
            overclock.require_offset(values[2])

    def write_configuration(self, values: tuple[float, ...], *, before: tuple[float, ...]) -> None:
        self.require_configuration(values)
        limits = (values[0], values[1])
        current = before[:2]
        overclock = self.overclock() if len(values) == 3 else None
        offset = before[2] if overclock is not None else None
        if current != limits:
            if overclock is not None and offset != 0:
                overclock.write_offset(0)
                offset = 0
            self.write_range(limits)
        if overclock is not None and offset != values[2]:
            overclock.write_offset(values[2])

    def read_range(self) -> tuple[float, float]:
        limits = IgclFrequencyRange(size=ctypes.sizeof(IgclFrequencyRange))
        require_igcl_success(
            self.library.ctlFrequencyGetRange(self.domain, ctypes.byref(limits)),
            "igcl.core_frequency_range",
        )
        return float(limits.minimum_mhz), float(limits.maximum_mhz)

    def require_range(self, limits: tuple[float, float]) -> None:
        if not self.minimum_mhz <= limits[0] <= limits[1] <= self.maximum_mhz:
            raise ValidationError("Intel core range conflicts with its hardware bounds.")

    def write_range(self, limits: tuple[float, float]) -> None:
        native = IgclFrequencyRange(
            size=ctypes.sizeof(IgclFrequencyRange), minimum_mhz=limits[0], maximum_mhz=limits[1]
        )
        require_igcl_success(
            self.library.ctlFrequencySetRange(self.domain, ctypes.byref(native)),
            "igcl.core_frequency_write",
        )

    def available_clocks(self) -> tuple[int, ...]:
        count = ctypes.c_uint32()
        require_igcl_success(
            self.library.ctlFrequencyGetAvailableClocks(self.domain, ctypes.byref(count), None),
            "igcl.core_frequency_count",
        )
        capacity = count.value
        if not 0 < capacity <= 1024:
            raise StateError("Intel core frequency list exceeds its bounded capacity.")
        values = (ctypes.c_double * capacity)()
        require_igcl_success(
            self.library.ctlFrequencyGetAvailableClocks(self.domain, ctypes.byref(count), values),
            "igcl.core_frequencies",
        )
        if count.value > capacity:
            raise StateError("Intel core frequency list changed during acquisition.")
        return tuple(
            sorted(
                {
                    int(value)
                    for value in values[: count.value]
                    if value.is_integer() and self.minimum_mhz <= value <= self.maximum_mhz
                }
            )
        )


def _bind_frequency_library(library: ctypes.CDLL) -> None:
    handle = ctypes.c_void_p
    count = ctypes.POINTER(ctypes.c_uint32)
    declarations = (
        (library.ctlEnumFrequencyDomains, (handle, count, ctypes.POINTER(handle))),
        (library.ctlFrequencyGetProperties, (handle, ctypes.POINTER(IgclFrequencyProperties))),
        (library.ctlFrequencyGetRange, (handle, ctypes.POINTER(IgclFrequencyRange))),
        (library.ctlFrequencySetRange, (handle, ctypes.POINTER(IgclFrequencyRange))),
        (library.ctlFrequencyGetState, (handle, ctypes.POINTER(IgclFrequencyState))),
        (library.ctlFrequencyGetAvailableClocks, (handle, count, ctypes.POINTER(ctypes.c_double))),
    )
    for function, argument_types in declarations:
        function.argtypes = argument_types
        function.restype = ctypes.c_uint32


def _core_domain(adapter: IgclAdapter) -> IgclCoreFrequency:
    count = ctypes.c_uint32()
    library = adapter.library
    require_igcl_success(
        library.ctlEnumFrequencyDomains(adapter.handle, ctypes.byref(count), None),
        "igcl.frequency_domain_count",
    )
    capacity = count.value
    if not 0 < capacity <= 32:
        raise StateError("Intel frequency domain inventory exceeds its bounded capacity.")
    domains = (ctypes.c_void_p * capacity)()
    require_igcl_success(
        library.ctlEnumFrequencyDomains(adapter.handle, ctypes.byref(count), domains),
        "igcl.frequency_domains",
    )
    if count.value > capacity:
        raise StateError("Intel frequency domain inventory changed during acquisition.")
    cores: list[IgclCoreFrequency] = []
    for domain in domains[: count.value]:
        if domain is None:
            raise StateError("Intel driver returned an empty frequency domain.")
        properties = IgclFrequencyProperties(size=ctypes.sizeof(IgclFrequencyProperties))
        require_igcl_success(
            library.ctlFrequencyGetProperties(domain, ctypes.byref(properties)),
            "igcl.frequency_properties",
        )
        if properties.type == 0:
            cores.append(
                IgclCoreFrequency(
                    library,
                    adapter.handle,
                    domain,
                    properties.minimum_mhz,
                    properties.maximum_mhz,
                    properties.can_control == 1,
                )
            )
    if len(cores) != 1:
        raise StateError("Intel driver did not identify one physical graphics core domain.")
    return cores[0]


@contextmanager
def open_igcl_core_frequency(pci_bdf: str) -> Generator[IgclCoreFrequency]:
    if (
        ctypes.sizeof(IgclFrequencyProperties),
        ctypes.sizeof(IgclFrequencyRange),
        ctypes.sizeof(IgclFrequencyState),
    ) != (32, 24, 56):
        raise ValidationError("Intel Windows frequency structures violate their native ABI.")
    with open_igcl_adapter(pci_bdf) as adapter:
        _bind_frequency_library(adapter.library)
        yield _core_domain(adapter)


def read_igcl_core_clock(pci_bdf: str) -> float | None:
    with open_igcl_core_frequency(pci_bdf) as core:
        state = IgclFrequencyState(size=ctypes.sizeof(IgclFrequencyState))
        require_igcl_success(
            core.library.ctlFrequencyGetState(core.domain, ctypes.byref(state)),
            "igcl.core_frequency_state",
        )
        actual = float(state.actual_mhz)
        return actual if math.isfinite(actual) and actual >= 0 else None
