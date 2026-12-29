"""SoAI - ADL OverDrive N and thermal controller reads for older AMD generations [backend/hardware/vendors/amd/adl_legacy_queries.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import ctypes
from typing import TYPE_CHECKING

from core.errors.exceptions import StateError, ValidationError
from hardware.vendors.amd.adl_legacy_abi import (
    ADL_FAN_SPEED_PERCENT,
    ADL_FAN_USER_DEFINED,
    ADL_LEVELS_CURRENT,
    ADL_LEVELS_DEFAULT,
    bind_adl_performance_functions,
    bind_adl_thermal_functions,
)
from hardware.vendors.amd.adl_observations import (
    AdlFeatureObservation,
    AdlPerformanceDomain,
    AdlPerformanceLevel,
    AdlPerformanceObservation,
    AdlThermalFanObservation,
)

if TYPE_CHECKING:
    from hardware.vendors.amd.adl_observations import AdlAdapterObservation
    from hardware.vendors.amd.adl_session import AdlSession

__all__ = ("read_adl_performance", "read_adl_thermal_fans")

_MAXIMUM_THERMAL_CONTROLLERS = 16
_FAN_READS_AND_WRITES_PERCENT = 0x3
_CORE_LEVELS_ADJUSTABLE = 0x1
_MEMORY_LEVELS_ADJUSTABLE = 0x2
_POWER_LIMIT_ADJUSTABLE = 0x200
_CAPABILITY_INTEGERS = 52


def read_adl_performance(
    session: AdlSession, adapter: AdlAdapterObservation
) -> AdlPerformanceObservation | None:
    session.require_live()
    library = session.library
    if not bind_adl_performance_functions(library):
        return None
    native = (ctypes.c_int32 * _CAPABILITY_INTEGERS)()
    status = library.ADL2_OverdriveN_CapabilitiesX2_Get(
        session.context, adapter.adapter_index, native
    )
    _require_success(status, "ADL performance capabilities are unavailable.")
    level_count, flags = native[0], native[1]
    if not 1 <= level_count <= 32:
        raise ValidationError("ADL performance level count is outside its supported bounds.")

    def bounds(position: int) -> AdlFeatureObservation:
        offset = 2 + position * 5
        return AdlFeatureObservation(
            flags, native[offset + 1], native[offset + 2], native[offset + 4]
        )

    def levels(memory_clocks: bool, mode: int) -> tuple[AdlPerformanceLevel, ...]:
        buffer = (ctypes.c_int32 * (3 + level_count * 4))()
        buffer[0], buffer[1], buffer[2] = ctypes.sizeof(buffer), mode, level_count
        status = (
            library.ADL2_OverdriveN_MemoryClocksX2_Get(
                session.context, adapter.adapter_index, buffer
            )
            if memory_clocks
            else library.ADL2_OverdriveN_SystemClocksX2_Get(
                session.context, adapter.adapter_index, buffer
            )
        )
        _require_success(status, "ADL performance levels are unavailable.")
        rows = (buffer[3 + index * 4 : 7 + index * 4] for index in range(level_count))
        return tuple(
            AdlPerformanceLevel(index, clock, voltage, enabled != 0, control)
            for index, (clock, voltage, enabled, control) in enumerate(rows)
            if clock > 0
        )

    def domain(memory_clocks: bool, flag: int) -> AdlPerformanceDomain | None:
        limits = bounds(int(memory_clocks))
        if not flags & flag or limits.minimum >= limits.maximum:
            return None
        return AdlPerformanceDomain(
            limits.minimum,
            limits.maximum,
            level_count,
            levels(memory_clocks, ADL_LEVELS_CURRENT),
            levels(memory_clocks, ADL_LEVELS_DEFAULT),
        )

    core = domain(False, _CORE_LEVELS_ADJUSTABLE)
    memory = domain(True, _MEMORY_LEVELS_ADJUSTABLE)
    power_limits = bounds(3)
    power = None
    configured = (ctypes.c_int32 * 3)()
    if flags & _POWER_LIMIT_ADJUSTABLE and power_limits.minimum < power_limits.maximum:
        power = power_limits
        _require_success(
            library.ADL2_OverdriveN_PowerLimit_Get(
                session.context, adapter.adapter_index, configured
            ),
            "ADL configured power limit is unavailable.",
        )
    session.require_live()
    return AdlPerformanceObservation(core, memory, power, configured[1], configured[2])


def read_adl_thermal_fans(
    session: AdlSession, adapter: AdlAdapterObservation
) -> tuple[AdlThermalFanObservation, ...]:
    session.require_live()
    library = session.library
    if not bind_adl_thermal_functions(library):
        return ()
    fans: list[AdlThermalFanObservation] = []
    for controller in range(_MAXIMUM_THERMAL_CONTROLLERS):
        thermal = (ctypes.c_int32 * 4)(16)
        if library.ADL2_Overdrive5_ThermalDevices_Enum(
            session.context, adapter.adapter_index, controller, thermal
        ):
            break
        information = (ctypes.c_int32 * 6)(24)
        _require_success(
            library.ADL2_Overdrive5_FanSpeedInfo_Get(
                session.context, adapter.adapter_index, controller, information
            ),
            "ADL fan range is unavailable.",
        )
        minimum, maximum = information[2], information[3]
        if (
            information[1] & _FAN_READS_AND_WRITES_PERCENT != _FAN_READS_AND_WRITES_PERCENT
            or not 0 <= minimum < maximum <= 100
        ):
            continue
        speed = (ctypes.c_int32 * 4)(16, ADL_FAN_SPEED_PERCENT)
        _require_success(
            library.ADL2_Overdrive5_FanSpeed_Get(
                session.context, adapter.adapter_index, controller, speed
            ),
            "ADL configured fan speed is unavailable.",
        )
        fans.append(
            AdlThermalFanObservation(
                controller,
                minimum,
                maximum,
                speed[2] if speed[3] & ADL_FAN_USER_DEFINED else None,
            )
        )
    session.require_live()
    return tuple(fans)


def _require_success(status: int, message: str) -> None:
    if status != 0:
        raise StateError(message, details={"native_status": status})
