"""SoAI - ADL sensor acquisition across current and older AMD generations [backend/hardware/vendors/amd/adl_sensors.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import ctypes
from typing import TYPE_CHECKING

from core.errors.exceptions import StateError
from core.timing.epoch import epoch_ms
from hardware.vendors.amd.adl_legacy_abi import (
    ADL_FAN_SPEED_PERCENT,
    ADL_FAN_SPEED_RPM,
    bind_adl_activity_functions,
)
from hardware.vendors.amd.adl_pmlog import read_adl_pmlog

if TYPE_CHECKING:
    from core.types.json import JSONDict
    from hardware.vendors.amd.adl_observations import AdlAdapterObservation
    from hardware.vendors.amd.adl_session import AdlSession

__all__ = ("read_adl_sensors",)

_ACTIVITY_INTEGERS = 11
_NATIVE_CLOCK_UNITS_PER_MHZ = 100
_NATIVE_POWER_UNITS_PER_WATT = 256
_TOTAL_BOARD_POWER = 0


def read_adl_sensors(session: AdlSession, adapter: AdlAdapterObservation) -> JSONDict:
    try:
        return read_adl_pmlog(session, adapter)
    except StateError:
        if session.pmlog_leases:
            raise
        metrics = _read_older_sensors(session, adapter)
        if not metrics:
            raise
        return metrics


def _read_older_sensors(session: AdlSession, adapter: AdlAdapterObservation) -> JSONDict:
    session.require_live()
    library, index = session.library, adapter.adapter_index
    metrics: JSONDict = {}
    if not bind_adl_activity_functions(library):
        return metrics
    activity = (ctypes.c_int32 * _ACTIVITY_INTEGERS)(4 * _ACTIVITY_INTEGERS)
    if library.ADL2_Overdrive5_CurrentActivity_Get(session.context, index, activity) == 0:
        for field, clock in (("core_clock_mhz", activity[1]), ("mem_clock_mhz", activity[2])):
            if clock > 0:
                metrics[field] = clock // _NATIVE_CLOCK_UNITS_PER_MHZ
        if metrics and 0 <= activity[4] <= 100:
            metrics["utilization"] = activity[4]
    temperature = (ctypes.c_int32 * 2)(8)
    if library.ADL2_Overdrive5_Temperature_Get(session.context, index, 0, temperature) == 0:
        metrics["temperature"] = temperature[1] / 1000
    for field, unit in (
        ("fan_speed", ADL_FAN_SPEED_PERCENT),
        ("fan_speed_rpm", ADL_FAN_SPEED_RPM),
    ):
        speed = (ctypes.c_int32 * 4)(16, unit)
        if (
            library.ADL2_Overdrive5_FanSpeed_Get(session.context, index, 0, speed) == 0
            and speed[2] >= 0
        ):
            metrics[field] = speed[2]
    power = ctypes.c_int32()
    if (
        library.ADL2_Overdrive6_CurrentPower_Get(
            session.context, index, _TOTAL_BOARD_POWER, ctypes.byref(power)
        )
        == 0
        and power.value > 0
    ):
        metrics["power_draw_watts"] = round(power.value / _NATIVE_POWER_UNITS_PER_WATT, 1)
    if metrics:
        session.require_live()
        metrics["telemetry_observed_at_ms"] = epoch_ms()
    return metrics
