"""SoAI - ADL OverDrive N and thermal controller exports of older AMD generations [backend/hardware/vendors/amd/adl_legacy_abi.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import ctypes

__all__ = (
    "ADL_FAN_SPEED_PERCENT",
    "ADL_FAN_SPEED_RPM",
    "ADL_FAN_USER_DEFINED",
    "ADL_LEVELS_CURRENT",
    "ADL_LEVELS_DEFAULT",
    "ADL_LEVELS_MANUAL",
    "bind_adl_activity_functions",
    "bind_adl_performance_functions",
    "bind_adl_thermal_functions",
)

ADL_LEVELS_CURRENT = 0
ADL_LEVELS_DEFAULT = 1
ADL_LEVELS_MANUAL = 3
ADL_FAN_SPEED_PERCENT = 1
ADL_FAN_SPEED_RPM = 2
ADL_FAN_USER_DEFINED = 1


def bind_adl_performance_functions(library: ctypes.CDLL) -> bool:
    try:
        for function in (
            library.ADL2_OverdriveN_CapabilitiesX2_Get,
            library.ADL2_OverdriveN_SystemClocksX2_Get,
            library.ADL2_OverdriveN_SystemClocksX2_Set,
            library.ADL2_OverdriveN_MemoryClocksX2_Get,
            library.ADL2_OverdriveN_MemoryClocksX2_Set,
            library.ADL2_OverdriveN_PowerLimit_Get,
            library.ADL2_OverdriveN_PowerLimit_Set,
        ):
            function.argtypes = [ctypes.c_void_p, ctypes.c_int32, ctypes.c_void_p]
            function.restype = ctypes.c_int32
    except AttributeError:
        return False
    return True


def bind_adl_thermal_functions(library: ctypes.CDLL) -> bool:
    try:
        for function in (
            library.ADL2_Overdrive5_ThermalDevices_Enum,
            library.ADL2_Overdrive5_FanSpeedInfo_Get,
            library.ADL2_Overdrive5_FanSpeed_Get,
            library.ADL2_Overdrive5_FanSpeed_Set,
        ):
            function.argtypes = [ctypes.c_void_p, ctypes.c_int32, ctypes.c_int32, ctypes.c_void_p]
            function.restype = ctypes.c_int32
        library.ADL2_Overdrive5_FanSpeedToDefault_Set.argtypes = [
            ctypes.c_void_p,
            ctypes.c_int32,
            ctypes.c_int32,
        ]
        library.ADL2_Overdrive5_FanSpeedToDefault_Set.restype = ctypes.c_int32
    except AttributeError:
        return False
    return True


def bind_adl_activity_functions(library: ctypes.CDLL) -> bool:
    try:
        for function in (
            library.ADL2_Overdrive5_Temperature_Get,
            library.ADL2_Overdrive5_FanSpeed_Get,
            library.ADL2_Overdrive6_CurrentPower_Get,
        ):
            function.argtypes = [ctypes.c_void_p, ctypes.c_int32, ctypes.c_int32, ctypes.c_void_p]
            function.restype = ctypes.c_int32
        library.ADL2_Overdrive5_CurrentActivity_Get.argtypes = [
            ctypes.c_void_p,
            ctypes.c_int32,
            ctypes.c_void_p,
        ]
        library.ADL2_Overdrive5_CurrentActivity_Get.restype = ctypes.c_int32
    except AttributeError:
        return False
    return True
