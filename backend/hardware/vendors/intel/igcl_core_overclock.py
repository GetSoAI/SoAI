"""SoAI - Intel physical core overclock constraints and offsets [backend/hardware/vendors/intel/igcl_core_overclock.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import ctypes
import math
from dataclasses import dataclass

from core.errors.exceptions import StateError, ValidationError
from hardware.vendors.intel.igcl_windows import (
    read_igcl_overclock_properties,
    require_igcl_success,
)

__all__ = (
    "IgclCoreOverclock",
    "read_igcl_core_overclock",
)


@dataclass(frozen=True, slots=True)
class IgclCoreOverclock:
    library: ctypes.CDLL
    adapter: int
    minimum: int
    maximum: int
    step: int
    reference: int

    def require_offset(self, value: float) -> None:
        if not math.isfinite(value) or not self.minimum <= value <= self.maximum:
            raise ValidationError("Intel core offset conflicts with its hardware constraints.")

    def read_offset(self) -> float:
        value = ctypes.c_double()
        require_igcl_success(
            self.library.ctlOverclockGpuFrequencyOffsetGetV2(self.adapter, ctypes.byref(value)),
            "igcl.core_offset_read",
        )
        self.require_offset(value.value)
        return value.value

    def write_offset(self, value: float) -> None:
        self.require_offset(value)
        require_igcl_success(
            self.library.ctlOverclockGpuFrequencyOffsetSetV2(self.adapter, value),
            "igcl.core_offset_write",
        )


def read_igcl_core_overclock(
    library: ctypes.CDLL, adapter: int, maximum_mhz: float
) -> IgclCoreOverclock | None:
    properties = read_igcl_overclock_properties(library, adapter)
    if properties is None or properties.supported == 0:
        return None
    field = properties.graphics_clock_offset
    if field.supported == 0:
        return None
    bounds = (field.minimum, field.maximum, field.step, field.reference, field.default)
    if (
        (
            properties.supported,
            field.supported,
            field.relative,
            field.reference_available,
            field.unit,
        )
        != (1, 1, 1, 1, 0)
        or not all(math.isfinite(value) and value.is_integer() for value in bounds)
        or not -1_000_000 <= field.minimum <= field.default == 0 <= field.maximum <= 1_000_000
        or not 0 < field.step <= 1_000_000
    ):
        raise StateError("Intel driver returned contradictory core overclock constraints.")
    if (
        field.reference != maximum_mhz
        or field.minimum % field.step
        or field.maximum % field.step
        or field.maximum / field.step > 16_384
    ):
        raise StateError("Intel driver returned contradictory core overclock constraints.")
    library.ctlOverclockGpuFrequencyOffsetGetV2.argtypes = (
        ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_double),
    )
    library.ctlOverclockGpuFrequencyOffsetGetV2.restype = ctypes.c_uint32
    library.ctlOverclockGpuFrequencyOffsetSetV2.argtypes = (ctypes.c_void_p, ctypes.c_double)
    library.ctlOverclockGpuFrequencyOffsetSetV2.restype = ctypes.c_uint32
    return IgclCoreOverclock(
        library,
        adapter,
        int(field.minimum),
        int(field.maximum),
        int(field.step),
        int(field.reference),
    )
