"""SoAI - Windows graphics adapter address and kernel observations [backend/core/hardware/windows_adapter_address.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import ctypes
import struct
from dataclasses import dataclass

from core.errors.exceptions import StateError, ValidationError
from core.platform.os import is_windows
from core.system.windows_ctypes import load_windows_library

__all__ = (
    "WindowsAdapterObservation",
    "load_windows_adapter_library",
    "read_windows_adapter_address",
    "read_windows_adapter_roster",
)

KMTQAITYPE_GETSEGMENTSIZE = 3
KMTQAITYPE_ADAPTERADDRESS = 6
KMTQAITYPE_PHYSICALADAPTERCOUNT = 30
KMTQAITYPE_ADAPTERPERFDATA = 62
MAXIMUM_ADAPTERS = 128


@dataclass(frozen=True, slots=True)
class WindowsAdapterObservation:
    address: tuple[int, int, int]
    dedicated_bytes: int | None
    memory_clock_hz: int | None
    temperature_deci_celsius: int | None
    fan_speed_rpm: int | None = None


class WindowsLuid(ctypes.Structure):
    _fields_ = (("low_part", ctypes.c_uint32), ("high_part", ctypes.c_int32))


class OpenAdapterFromLuid(ctypes.Structure):
    _fields_ = (("adapter_luid", WindowsLuid), ("adapter", ctypes.c_uint32))


class QueryAdapterInfo(ctypes.Structure):
    _fields_ = (
        ("adapter", ctypes.c_uint32),
        ("type", ctypes.c_int32),
        ("private_driver_data", ctypes.c_void_p),
        ("private_driver_data_size", ctypes.c_uint32),
    )


class AdapterAddress(ctypes.Structure):
    _fields_ = (
        ("bus_number", ctypes.c_uint32),
        ("device_number", ctypes.c_uint32),
        ("function_number", ctypes.c_uint32),
    )


class CloseAdapter(ctypes.Structure):
    _fields_ = (("adapter", ctypes.c_uint32),)


class AdapterDescription(ctypes.Structure):
    _fields_ = (
        ("adapter", ctypes.c_uint32),
        ("luid", WindowsLuid),
        ("source_count", ctypes.c_uint32),
        ("precise_regions_preferred", ctypes.c_uint32),
    )


class EnumerateAdapters(ctypes.Structure):
    _fields_ = (("count", ctypes.c_uint32), ("adapters", ctypes.POINTER(AdapterDescription)))


class AdapterMemoryCapacity(ctypes.Structure):
    _fields_ = (
        ("dedicated_video", ctypes.c_uint64),
        ("dedicated_system", ctypes.c_uint64),
        ("shared_system", ctypes.c_uint64),
    )


class AdapterPerformance(ctypes.Structure):
    _fields_ = (
        ("physical_index", ctypes.c_uint32),
        ("memory_frequency", ctypes.c_uint64),
        ("memory_frequency_max", ctypes.c_uint64),
        ("memory_frequency_max_overclocked", ctypes.c_uint64),
        ("memory_bandwidth", ctypes.c_uint64),
        ("pcie_bandwidth", ctypes.c_uint64),
        ("fan_rpm", ctypes.c_uint32),
        ("power_tenths_percent", ctypes.c_uint32),
        ("temperature_deci_celsius", ctypes.c_uint32),
        ("power_state_override", ctypes.c_ubyte),
    )


def load_windows_adapter_library() -> ctypes.CDLL | None:
    return load_windows_library("gdi32") if is_windows() else None


def read_windows_adapter_address(
    library: ctypes.CDLL, device_luid: bytes
) -> tuple[int, int, int] | None:
    library.D3DKMTOpenAdapterFromLuid.argtypes = [ctypes.POINTER(OpenAdapterFromLuid)]
    library.D3DKMTOpenAdapterFromLuid.restype = ctypes.c_int32
    _bind_adapter_queries(library)
    low_part, high_part = struct.unpack("<Ii", device_luid)
    request = OpenAdapterFromLuid(adapter_luid=WindowsLuid(low_part=low_part, high_part=high_part))
    if library.D3DKMTOpenAdapterFromLuid(ctypes.byref(request)) != 0 or not request.adapter:
        return None
    try:
        return _read_adapter_pci_address(library, request.adapter)
    finally:
        status = library.D3DKMTCloseAdapter(ctypes.byref(CloseAdapter(adapter=request.adapter)))
        if status != 0:
            raise StateError(
                "Windows display adapter handle could not be released.", details={"status": status}
            )


def read_windows_adapter_roster(library: ctypes.CDLL) -> tuple[WindowsAdapterObservation, ...]:
    if (
        ctypes.sizeof(AdapterDescription) != 20
        or ctypes.sizeof(EnumerateAdapters) != 16
        or ctypes.sizeof(AdapterMemoryCapacity) != 24
        or ctypes.sizeof(AdapterPerformance) != 64
    ):
        raise ValidationError("Windows display adapter structures violate their native ABI.")
    library.D3DKMTEnumAdapters2.argtypes = [ctypes.POINTER(EnumerateAdapters)]
    library.D3DKMTEnumAdapters2.restype = ctypes.c_int32
    _bind_adapter_queries(library)
    request = EnumerateAdapters()
    status = library.D3DKMTEnumAdapters2(ctypes.byref(request))
    if status != 0 or request.count > MAXIMUM_ADAPTERS:
        raise StateError(
            "Windows display adapter count acquisition failed.", details={"status": status}
        )
    if not request.count:
        return ()
    capacity = request.count
    adapters = (AdapterDescription * capacity)()
    request = EnumerateAdapters(count=capacity, adapters=adapters)
    status = library.D3DKMTEnumAdapters2(ctypes.byref(request))
    if status != 0:
        raise StateError("Windows display adapter enumeration failed.", details={"status": status})
    handles = tuple(adapter.adapter for adapter in adapters[: min(capacity, request.count)])
    try:
        if request.count > capacity or 0 in handles or len(set(handles)) != len(handles):
            raise ValidationError("Windows display adapter enumeration returned invalid handles.")
        observations: list[WindowsAdapterObservation] = []
        for handle in handles:
            observation = _read_physical_observation(library, handle)
            if observation is not None:
                observations.append(observation)
        return tuple(observations)
    finally:
        close_failures = [
            handle
            for handle in dict.fromkeys(handles)
            if handle
            and library.D3DKMTCloseAdapter(ctypes.byref(CloseAdapter(adapter=handle))) != 0
        ]
        if close_failures:
            raise StateError("Windows display adapter handles could not be released.")


def _bind_adapter_queries(library: ctypes.CDLL) -> None:
    library.D3DKMTQueryAdapterInfo.argtypes = [ctypes.POINTER(QueryAdapterInfo)]
    library.D3DKMTQueryAdapterInfo.restype = ctypes.c_int32
    library.D3DKMTCloseAdapter.argtypes = [ctypes.POINTER(CloseAdapter)]
    library.D3DKMTCloseAdapter.restype = ctypes.c_int32


def _read_adapter_query(
    library: ctypes.CDLL, handle: int, query_type: int, value: ctypes.Structure | ctypes.c_uint32
) -> bool:
    query = QueryAdapterInfo(
        adapter=handle,
        type=query_type,
        private_driver_data=ctypes.addressof(value),
        private_driver_data_size=ctypes.sizeof(value),
    )
    status: int = library.D3DKMTQueryAdapterInfo(ctypes.byref(query))
    return status == 0


def _read_adapter_pci_address(library: ctypes.CDLL, handle: int) -> tuple[int, int, int] | None:
    address = AdapterAddress()
    if not _read_adapter_query(library, handle, KMTQAITYPE_ADAPTERADDRESS, address):
        return None
    if not (
        0 <= address.bus_number <= 255
        and 0 <= address.device_number <= 31
        and 0 <= address.function_number <= 7
    ):
        return None
    return (address.bus_number, address.device_number, address.function_number)


def _read_physical_observation(
    library: ctypes.CDLL, handle: int
) -> WindowsAdapterObservation | None:
    address = _read_adapter_pci_address(library, handle)
    if address is None:
        return None
    physical_count = ctypes.c_uint32()
    if (
        not _read_adapter_query(library, handle, KMTQAITYPE_PHYSICALADAPTERCOUNT, physical_count)
        or physical_count.value != 1
    ):
        return None
    capacity = AdapterMemoryCapacity()
    performance = AdapterPerformance()
    memory_read = _read_adapter_query(library, handle, KMTQAITYPE_GETSEGMENTSIZE, capacity)
    performance_read = _read_adapter_query(library, handle, KMTQAITYPE_ADAPTERPERFDATA, performance)
    return WindowsAdapterObservation(
        address,
        capacity.dedicated_video if memory_read and capacity.dedicated_video > 0 else None,
        (
            performance.memory_frequency
            if performance_read and performance.memory_frequency > 0
            else None
        ),
        (
            performance.temperature_deci_celsius
            if performance_read and performance.temperature_deci_celsius > 0
            else None
        ),
        performance.fan_rpm if performance_read and performance.fan_rpm > 0 else None,
    )
