"""SoAI - NvAPI native call and pointer protocols [backend/hardware/vendors/nvidia/nvapi/internal_protocols.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import ctypes
from typing import Protocol

from hardware.vendors.nvidia.nvapi_fan_types import (
    NvApiFanControl,
    NvApiFanStatus,
    NvApiLegacyCoolerLevels,
    NvApiLegacyCoolers,
)
from hardware.vendors.nvidia.nvapi_native_types import NvApiPstates
from hardware.vendors.nvidia.nvapi_power_types import NvApiPowerInfo, NvApiPowerStatus
from hardware.vendors.nvidia.nvapi_sensor_types import (
    NvApiClockFrequencies,
    NvApiDynamicPstates,
    NvApiThermalSettings,
)

__all__ = (
    "NvApiBusFunctionProtocol",
    "NvApiClockFrequenciesFunctionProtocol",
    "NvApiClockFrequenciesPointerProtocol",
    "NvApiDynamicPstatesFunctionProtocol",
    "NvApiDynamicPstatesPointerProtocol",
    "NvApiEnumPhysicalGpusFunctionProtocol",
    "NvApiFanControlFunctionProtocol",
    "NvApiFanControlPointerProtocol",
    "NvApiFanStatusFunctionProtocol",
    "NvApiFanStatusPointerProtocol",
    "NvApiLegacyCoolerLevelsFunctionProtocol",
    "NvApiLegacyCoolerLevelsPointerProtocol",
    "NvApiLegacyCoolersFunctionProtocol",
    "NvApiLegacyCoolersPointerProtocol",
    "NvApiPowerInfoFunctionProtocol",
    "NvApiPowerInfoPointerProtocol",
    "NvApiPowerStatusFunctionProtocol",
    "NvApiPowerStatusPointerProtocol",
    "NvApiPstatesFunctionProtocol",
    "NvApiPstatesPointerProtocol",
    "NvApiThermalSettingsFunctionProtocol",
    "NvApiThermalSettingsPointerProtocol",
    "NvApiUintPointerProtocol",
)


class NvApiDynamicPstatesPointerProtocol(Protocol):
    contents: NvApiDynamicPstates


class NvApiDynamicPstatesFunctionProtocol(Protocol):
    def __call__(
        self, handle: ctypes.c_void_p, output: NvApiDynamicPstatesPointerProtocol, /
    ) -> int: ...


class NvApiThermalSettingsPointerProtocol(Protocol):
    contents: NvApiThermalSettings


class NvApiThermalSettingsFunctionProtocol(Protocol):
    def __call__(
        self, handle: ctypes.c_void_p, sensor: int, output: NvApiThermalSettingsPointerProtocol, /
    ) -> int: ...


class NvApiClockFrequenciesPointerProtocol(Protocol):
    contents: NvApiClockFrequencies


class NvApiClockFrequenciesFunctionProtocol(Protocol):
    def __call__(
        self, handle: ctypes.c_void_p, output: NvApiClockFrequenciesPointerProtocol, /
    ) -> int: ...


class NvApiLegacyCoolersPointerProtocol(Protocol):
    contents: NvApiLegacyCoolers


class NvApiLegacyCoolersFunctionProtocol(Protocol):
    def __call__(
        self, handle: ctypes.c_void_p, cooler: int, output: NvApiLegacyCoolersPointerProtocol, /
    ) -> int: ...


class NvApiLegacyCoolerLevelsPointerProtocol(Protocol):
    contents: NvApiLegacyCoolerLevels


class NvApiLegacyCoolerLevelsFunctionProtocol(Protocol):
    def __call__(
        self,
        handle: ctypes.c_void_p,
        cooler: int,
        levels: NvApiLegacyCoolerLevelsPointerProtocol,
        /,
    ) -> int: ...


class NvApiFanControlPointerProtocol(Protocol):
    contents: NvApiFanControl


class NvApiFanStatusPointerProtocol(Protocol):
    contents: NvApiFanStatus


class NvApiPstatesPointerProtocol(Protocol):
    contents: NvApiPstates


class NvApiPowerInfoPointerProtocol(Protocol):
    contents: NvApiPowerInfo


class NvApiPowerStatusPointerProtocol(Protocol):
    contents: NvApiPowerStatus


class NvApiUintPointerProtocol(Protocol):
    contents: ctypes.c_uint32


class NvApiFanControlFunctionProtocol(Protocol):
    def __call__(self, handle: ctypes.c_void_p, info: NvApiFanControlPointerProtocol, /) -> int: ...


class NvApiFanStatusFunctionProtocol(Protocol):
    def __call__(self, handle: ctypes.c_void_p, info: NvApiFanStatusPointerProtocol, /) -> int: ...


class NvApiPstatesFunctionProtocol(Protocol):
    def __call__(self, handle: ctypes.c_void_p, info: NvApiPstatesPointerProtocol, /) -> int: ...


class NvApiPowerInfoFunctionProtocol(Protocol):
    def __call__(self, handle: ctypes.c_void_p, info: NvApiPowerInfoPointerProtocol, /) -> int: ...


class NvApiPowerStatusFunctionProtocol(Protocol):
    def __call__(
        self, handle: ctypes.c_void_p, info: NvApiPowerStatusPointerProtocol, /
    ) -> int: ...


class NvApiEnumPhysicalGpusFunctionProtocol(Protocol):
    def __call__(
        self, handles: ctypes.Array[ctypes.c_void_p], count: NvApiUintPointerProtocol, /
    ) -> int: ...


class NvApiBusFunctionProtocol(Protocol):
    def __call__(self, handle: ctypes.c_void_p, value: NvApiUintPointerProtocol, /) -> int: ...
