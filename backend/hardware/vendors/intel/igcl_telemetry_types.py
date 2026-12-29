"""SoAI - Intel power telemetry native ABI [backend/hardware/vendors/intel/igcl_telemetry_types.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import ctypes

__all__ = (
    "IgclTelemetryValue",
    "IgclTelemetryItem",
    "IgclTelemetryPsu",
    "IgclPowerTelemetry",
)


class IgclTelemetryValue(ctypes.Union):
    _fields_ = (
        ("int8", ctypes.c_int8),
        ("uint8", ctypes.c_uint8),
        ("int16", ctypes.c_int16),
        ("uint16", ctypes.c_uint16),
        ("int32", ctypes.c_int32),
        ("uint32", ctypes.c_uint32),
        ("int64", ctypes.c_int64),
        ("uint64", ctypes.c_uint64),
        ("float32", ctypes.c_float),
        ("float64", ctypes.c_double),
    )


class IgclTelemetryItem(ctypes.Structure):
    _fields_ = (
        ("supported", ctypes.c_uint8),
        ("unit", ctypes.c_int32),
        ("type", ctypes.c_int32),
        ("value", IgclTelemetryValue),
    )


class IgclTelemetryPsu(ctypes.Structure):
    _fields_ = (
        ("supported", ctypes.c_uint8),
        ("type", ctypes.c_int32),
        ("energy", IgclTelemetryItem),
        ("voltage", IgclTelemetryItem),
    )


class IgclPowerTelemetry(ctypes.Structure):
    _fields_ = (
        ("size", ctypes.c_uint32),
        ("version", ctypes.c_uint8),
        ("timestamp", IgclTelemetryItem),
        ("gpu_energy", IgclTelemetryItem),
        ("gpu_voltage", IgclTelemetryItem),
        ("gpu_clock", IgclTelemetryItem),
        ("gpu_temperature", IgclTelemetryItem),
        ("global_activity", IgclTelemetryItem),
        ("render_compute_activity", IgclTelemetryItem),
        ("media_activity", IgclTelemetryItem),
        ("gpu_power_limited", ctypes.c_uint8),
        ("gpu_temperature_limited", ctypes.c_uint8),
        ("gpu_current_limited", ctypes.c_uint8),
        ("gpu_voltage_limited", ctypes.c_uint8),
        ("gpu_utilization_limited", ctypes.c_uint8),
        ("vram_energy", IgclTelemetryItem),
        ("vram_voltage", IgclTelemetryItem),
        ("vram_clock", IgclTelemetryItem),
        ("vram_effective_clock", IgclTelemetryItem),
        ("vram_read_counter", IgclTelemetryItem),
        ("vram_write_counter", IgclTelemetryItem),
        ("vram_temperature", IgclTelemetryItem),
        ("vram_power_limited", ctypes.c_uint8),
        ("vram_temperature_limited", ctypes.c_uint8),
        ("vram_current_limited", ctypes.c_uint8),
        ("vram_voltage_limited", ctypes.c_uint8),
        ("vram_utilization_limited", ctypes.c_uint8),
        ("card_energy", IgclTelemetryItem),
        ("psu", IgclTelemetryPsu * 5),
        ("fan_speed", IgclTelemetryItem * 5),
        ("gpu_vr_temperature", IgclTelemetryItem),
        ("vram_vr_temperature", IgclTelemetryItem),
        ("sa_vr_temperature", IgclTelemetryItem),
        ("gpu_effective_clock", IgclTelemetryItem),
        ("gpu_over_voltage_percent", IgclTelemetryItem),
        ("gpu_power_percent", IgclTelemetryItem),
        ("gpu_temperature_percent", IgclTelemetryItem),
        ("vram_read_bandwidth", IgclTelemetryItem),
        ("vram_write_bandwidth", IgclTelemetryItem),
    )
