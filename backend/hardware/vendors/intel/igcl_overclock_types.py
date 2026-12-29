"""SoAI - Intel overclock property ABI shared by native domains [backend/hardware/vendors/intel/igcl_overclock_types.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import ctypes

__all__ = (
    "IgclOverclockField",
    "IgclOverclockProperties",
)


class IgclOverclockField(ctypes.Structure):
    _fields_ = (
        ("supported", ctypes.c_uint8),
        ("relative", ctypes.c_uint8),
        ("reference_available", ctypes.c_uint8),
        ("unit", ctypes.c_int32),
        ("minimum", ctypes.c_double),
        ("maximum", ctypes.c_double),
        ("step", ctypes.c_double),
        ("default", ctypes.c_double),
        ("reference", ctypes.c_double),
    )


class IgclOverclockProperties(ctypes.Structure):
    _fields_ = (
        ("size", ctypes.c_uint32),
        ("version", ctypes.c_uint8),
        ("supported", ctypes.c_uint8),
        ("graphics_clock_offset", IgclOverclockField),
        ("graphics_voltage_offset", IgclOverclockField),
        ("vram_clock_offset", IgclOverclockField),
        ("vram_voltage_offset", IgclOverclockField),
        ("power_limit", IgclOverclockField),
        ("temperature_limit", IgclOverclockField),
        ("vram_speed_limit", IgclOverclockField),
        ("curve_voltage_limit", IgclOverclockField),
        ("curve_frequency_limit", IgclOverclockField),
    )
