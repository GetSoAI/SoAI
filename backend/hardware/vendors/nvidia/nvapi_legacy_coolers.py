"""SoAI - NvAPI cooler interface of older NVIDIA generations [backend/hardware/vendors/nvidia/nvapi_legacy_coolers.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import ctypes
from typing import TYPE_CHECKING

from core.errors.exceptions import StateError, ValidationError
from hardware.vendors.nvidia.nvapi_fan_types import (
    NvApiFanControl,
    NvApiFanControlEntry,
    NvApiFanStatus,
    NvApiFanStatusEntry,
    NvApiLegacyCoolerLevels,
    NvApiLegacyCoolers,
)
from hardware.vendors.nvidia.nvapi_function_acquisition import (
    require_nvapi_native_success,
    resolve_nvapi_function,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from hardware.vendors.nvidia.nvapi.internal_protocols import (
        NvApiFanControlFunctionProtocol,
        NvApiFanControlPointerProtocol,
    )

__all__ = (
    "query_legacy_coolers",
    "resolve_legacy_cooler_setter",
)

_ALL_COOLERS = 7
_MANUAL_POLICY = 1


def query_legacy_coolers(
    handle: ctypes.c_void_p, *, query_interface: Callable[[int], int | None]
) -> tuple[NvApiFanControl, NvApiFanStatus]:
    native = _read_coolers(handle, query_interface)
    control, status = NvApiFanControl(), NvApiFanStatus()
    control.version, status.version = 0x105AC, 0x106A8
    control.count = status.count = native.count
    for index in range(native.count):
        cooler = native.coolers[index]
        manual = int(cooler.policy == _MANUAL_POLICY)
        control.entries[index] = NvApiFanControlEntry(index, cooler.level, manual)
        status.entries[index] = NvApiFanStatusEntry(
            cooler_id=index, minimum=cooler.minimum, maximum=cooler.maximum, level=cooler.level
        )
    return control, status


def resolve_legacy_cooler_setter(
    *, query_interface: Callable[[int], int | None]
) -> NvApiFanControlFunctionProtocol | None:
    setter = resolve_nvapi_function("NvAPI_GPU_SetCoolerLevels", query_interface=query_interface)
    if setter is None:
        return None

    def set_coolers(handle: ctypes.c_void_p, info: NvApiFanControlPointerProtocol, /) -> int:
        native = _read_coolers(handle, query_interface)
        for index in range(info.contents.count):
            entry = info.contents.entries[index]
            levels = NvApiLegacyCoolerLevels()
            levels.levels[0].level = entry.level
            levels.levels[0].policy = (
                _MANUAL_POLICY
                if entry.mode == 1
                else native.coolers[entry.cooler_id].default_policy
            )
            status = setter(handle, entry.cooler_id, ctypes.pointer(levels))
            if status != 0:
                return status
        return 0

    return set_coolers


def _read_coolers(
    handle: ctypes.c_void_p, query_interface: Callable[[int], int | None]
) -> NvApiLegacyCoolers:
    getter = resolve_nvapi_function("NvAPI_GPU_GetCoolerSettings", query_interface=query_interface)
    if getter is None:
        raise StateError("NvAPI older cooler interface is unavailable.")
    native = NvApiLegacyCoolers()
    version = native.version
    require_nvapi_native_success(
        getter(handle, _ALL_COOLERS, ctypes.pointer(native)), actuator_invoked=False
    )
    if native.version != version or not 1 <= native.count <= len(native.coolers):
        raise ValidationError("NvAPI older cooler response is invalid.")
    return native
