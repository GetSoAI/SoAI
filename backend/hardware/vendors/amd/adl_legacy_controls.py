"""SoAI - ADL OverDrive N clocks, power limit and thermal controller fans of older AMD generations [backend/hardware/vendors/amd/adl_legacy_controls.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import ctypes
from typing import TYPE_CHECKING

from core.errors.exceptions import StateError, ValidationError
from core.hardware.gpu_control_operation_types import GPUControlUnsupportedError
from hardware.vendors.amd.adl_legacy_abi import (
    ADL_FAN_SPEED_PERCENT,
    ADL_FAN_USER_DEFINED,
    ADL_LEVELS_DEFAULT,
    ADL_LEVELS_MANUAL,
    bind_adl_performance_functions,
    bind_adl_thermal_functions,
)
from hardware.vendors.amd.adl_observations import AdlFieldControl, AdlFieldMember

if TYPE_CHECKING:
    from hardware.vendors.amd.adl_observations import (
        AdlControlObservation,
        AdlPerformanceDomain,
        AdlPerformanceLevel,
    )
    from hardware.vendors.amd.adl_session import AdlSession

__all__ = (
    "legacy_field_targets",
    "read_legacy_field",
    "write_legacy_field",
)

_NATIVE_CLOCK_UNITS_PER_MHZ = 100
_PUBLIC_POWER_BASE = 100


def read_legacy_field(observation: AdlControlObservation, field: str) -> AdlFieldControl:
    if field == "fan_speed":
        return _read_fans(observation)
    if field == "power_limit":
        return _read_power(observation)
    domain = _read_domain(observation, field)
    members = tuple(
        AdlFieldMember(
            f"odn:{field}:{level.index}",
            "10kHz",
            domain.minimum,
            domain.maximum,
            level.clock,
            None,
            default.clock,
        )
        for level, default in zip(domain.levels, domain.defaults, strict=True)
    )
    return AdlFieldControl(
        "MHz",
        -(-domain.minimum // _NATIVE_CLOCK_UNITS_PER_MHZ),
        domain.maximum // _NATIVE_CLOCK_UNITS_PER_MHZ,
        domain.defaults[-1].clock // _NATIVE_CLOCK_UNITS_PER_MHZ,
        domain.levels[-1].clock // _NATIVE_CLOCK_UNITS_PER_MHZ,
        None,
        members,
    )


def legacy_field_targets(
    control: AdlFieldControl, field: str, requested: int | None
) -> tuple[tuple[int | None, int | None], ...]:
    if field == "fan_speed":
        return tuple((requested, 0 if requested is None else 1) for _ in control.members)
    if requested is None:
        return tuple((member.default, None) for member in control.members)
    if field == "power_limit":
        return ((requested - _PUBLIC_POWER_BASE, None),)
    peak = requested * _NATIVE_CLOCK_UNITS_PER_MHZ
    lower_levels = tuple(
        (min(member.default or peak, peak), None) for member in control.members[:-1]
    )
    return (*lower_levels, (peak, None))


def write_legacy_field(
    session: AdlSession,
    observation: AdlControlObservation,
    field: str,
    targets: tuple[int | None, ...],
) -> tuple[int, ...]:
    session.require_live()
    if field == "fan_speed":
        return _write_fans(session, observation, targets)
    values = tuple(value for value in targets if value is not None)
    if len(values) != len(targets) or not bind_adl_performance_functions(session.library):
        raise StateError("ADL performance control lost its native target or export.")
    adapter_index = observation.adapter.adapter_index
    if field == "power_limit":
        performance = observation.performance
        if performance is None or performance.power is None:
            raise StateError("ADL power limit lost its physical observation.")
        automatic = values[0] == performance.power.default
        setting = (ctypes.c_int32 * 3)(
            ADL_LEVELS_DEFAULT if automatic else ADL_LEVELS_MANUAL,
            values[0],
            performance.maximum_temperature,
        )
        return (
            session.library.ADL2_OverdriveN_PowerLimit_Set(session.context, adapter_index, setting),
        )
    domain = _read_domain(observation, field)
    levels = _build_levels(domain, values)
    if field == "mem_clock":
        return (
            session.library.ADL2_OverdriveN_MemoryClocksX2_Set(
                session.context, adapter_index, levels
            ),
        )
    return (
        session.library.ADL2_OverdriveN_SystemClocksX2_Set(session.context, adapter_index, levels),
    )


def _build_levels(
    domain: AdlPerformanceDomain, clocks: tuple[int, ...]
) -> ctypes.Array[ctypes.c_int32]:
    automatic = clocks == tuple(level.clock for level in domain.defaults)
    buffer = (ctypes.c_int32 * (3 + domain.level_count * 4))()
    buffer[0] = ctypes.sizeof(buffer)
    buffer[1] = ADL_LEVELS_DEFAULT if automatic else ADL_LEVELS_MANUAL
    buffer[2] = domain.level_count
    for level, default, clock in zip(domain.levels, domain.defaults, clocks, strict=True):
        source = default if automatic else level
        offset = 3 + level.index * 4
        buffer[offset] = clock
        buffer[offset + 1] = _level_voltage(level, default, automatic)
        buffer[offset + 2] = int(source.enabled)
        buffer[offset + 3] = source.control
    return buffer


def _level_voltage(
    level: AdlPerformanceLevel, default: AdlPerformanceLevel, automatic: bool
) -> int:
    lowered_by_driver = level.clock < default.clock
    return default.voltage if automatic or lowered_by_driver else level.voltage


def _read_domain(observation: AdlControlObservation, field: str) -> AdlPerformanceDomain:
    performance = observation.performance
    domain = None
    if performance is not None and field == "core_clock":
        domain = performance.core
    elif performance is not None and field == "mem_clock":
        domain = performance.memory
    if domain is None:
        raise GPUControlUnsupportedError("ADL driver does not publish this control.")
    indexes = tuple(level.index for level in domain.levels)
    defaults = tuple(level.clock for level in domain.defaults)
    if (
        not indexes
        or indexes != tuple(level.index for level in domain.defaults)
        or defaults != tuple(sorted(defaults))
        or any(
            not domain.minimum <= level.clock <= domain.maximum
            for level in (*domain.levels, *domain.defaults)
        )
        or domain.levels[-1].clock != max(level.clock for level in domain.levels)
    ):
        raise ValidationError("ADL performance levels conflict with their actual range.")
    return domain


def _read_power(observation: AdlControlObservation) -> AdlFieldControl:
    performance = observation.performance
    if performance is None or performance.power is None:
        raise GPUControlUnsupportedError("ADL driver does not publish a power limit control.")
    limits, configured = performance.power, performance.power_percent
    if (
        limits.minimum <= -_PUBLIC_POWER_BASE
        or not limits.minimum <= limits.default <= limits.maximum
        or not limits.minimum <= configured <= limits.maximum
    ):
        raise ValidationError("ADL power limit conflicts with its actual range.")
    member = AdlFieldMember(
        "odn:power_limit", "%", limits.minimum, limits.maximum, configured, None, limits.default
    )
    return AdlFieldControl(
        "%",
        limits.minimum + _PUBLIC_POWER_BASE,
        limits.maximum + _PUBLIC_POWER_BASE,
        limits.default + _PUBLIC_POWER_BASE,
        configured + _PUBLIC_POWER_BASE,
        None,
        (member,),
    )


def _read_fans(observation: AdlControlObservation) -> AdlFieldControl:
    fans = observation.thermal_fans
    if not fans:
        raise GPUControlUnsupportedError("ADL driver does not publish a fan control.")
    minimum = max(fan.minimum for fan in fans)
    maximum = min(fan.maximum for fan in fans)
    if minimum >= maximum:
        raise ValidationError("ADL fans share no public percentage range.")
    configured = {fan.configured for fan in fans}
    return AdlFieldControl(
        "%",
        minimum,
        maximum,
        None,
        fans[0].configured if len(configured) == 1 else None,
        configured == {None},
        tuple(
            AdlFieldMember(
                f"od5:fan:{fan.controller}",
                "%",
                fan.minimum,
                fan.maximum,
                fan.configured,
                0 if fan.configured is None else 1,
                None,
            )
            for fan in fans
        ),
    )


def _write_fans(
    session: AdlSession, observation: AdlControlObservation, targets: tuple[int | None, ...]
) -> tuple[int, ...]:
    if not bind_adl_thermal_functions(session.library):
        raise StateError("ADL fan control native export is unavailable.")
    adapter_index = observation.adapter.adapter_index
    statuses: list[int] = []
    for fan, percent in zip(observation.thermal_fans, targets, strict=True):
        if percent is None:
            status = session.library.ADL2_Overdrive5_FanSpeedToDefault_Set(
                session.context, adapter_index, fan.controller
            )
        else:
            speed = (ctypes.c_int32 * 4)(16, ADL_FAN_SPEED_PERCENT, percent, ADL_FAN_USER_DEFINED)
            status = session.library.ADL2_Overdrive5_FanSpeed_Set(
                session.context, adapter_index, fan.controller, speed
            )
        statuses.append(status)
    return tuple(statuses)
