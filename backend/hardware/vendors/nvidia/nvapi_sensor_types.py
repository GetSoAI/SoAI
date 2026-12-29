"""SoAI - Native NvAPI utilization, temperature and clock sensor layouts [backend/hardware/vendors/nvidia/nvapi_sensor_types.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import ctypes

__all__ = (
    "NvApiClockFrequencies",
    "NvApiClockFrequency",
    "NvApiDynamicPstates",
    "NvApiThermalSensor",
    "NvApiThermalSettings",
    "NvApiUtilizationDomain",
)


class NvApiUtilizationDomain(ctypes.Structure):
    present: int
    percentage: int
    _fields_ = (("present", ctypes.c_uint32), ("percentage", ctypes.c_uint32))

    def __init__(self) -> None:
        super().__init__()
        self.present = 0
        self.percentage = 0


class NvApiDynamicPstates(ctypes.Structure):
    version: int
    flags: int
    utilization: ctypes.Array[NvApiUtilizationDomain]
    _fields_ = (
        ("version", ctypes.c_uint32),
        ("flags", ctypes.c_uint32),
        ("utilization", NvApiUtilizationDomain * 8),
    )

    def __init__(self) -> None:
        super().__init__()
        self.version = 0
        self.flags = 0
        self.utilization = (NvApiUtilizationDomain * 8)()


class NvApiThermalSensor(ctypes.Structure):
    current: int
    target: int
    _fields_ = (
        ("controller", ctypes.c_int32),
        ("default_minimum", ctypes.c_int32),
        ("default_maximum", ctypes.c_int32),
        ("current", ctypes.c_int32),
        ("target", ctypes.c_int32),
    )

    def __init__(self) -> None:
        super().__init__()
        self.current = 0
        self.target = 0


class NvApiThermalSettings(ctypes.Structure):
    version: int
    count: int
    sensors: ctypes.Array[NvApiThermalSensor]
    _fields_ = (
        ("version", ctypes.c_uint32),
        ("count", ctypes.c_uint32),
        ("sensors", NvApiThermalSensor * 3),
    )

    def __init__(self) -> None:
        super().__init__()
        self.version = ctypes.sizeof(NvApiThermalSettings) | (2 << 16)
        self.count = 0
        self.sensors = (NvApiThermalSensor * 3)()


class NvApiClockFrequency(ctypes.Structure):
    present: int
    frequency_khz: int
    _fields_ = (("present", ctypes.c_uint32), ("frequency_khz", ctypes.c_uint32))

    def __init__(self) -> None:
        super().__init__()
        self.present = 0
        self.frequency_khz = 0


class NvApiClockFrequencies(ctypes.Structure):
    version: int
    clock_type: int
    domains: ctypes.Array[NvApiClockFrequency]
    _fields_ = (
        ("version", ctypes.c_uint32),
        ("clock_type", ctypes.c_uint32),
        ("domains", NvApiClockFrequency * 32),
    )

    def __init__(self) -> None:
        super().__init__()
        self.version = ctypes.sizeof(NvApiClockFrequencies) | (2 << 16)
        self.clock_type = 0
        self.domains = (NvApiClockFrequency * 32)()
