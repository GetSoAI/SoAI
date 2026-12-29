"""SoAI - Windows Level Zero GPU identity and driver observations [backend/hardware/vendors/intel/level_zero_windows.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import ctypes
import threading
from uuid import UUID

from core.errors.exception_logging import log_handled_exception
from core.errors.exceptions import StateError
from core.logging.trace import get_logger
from core.system.windows_ctypes import load_windows_system_library
from core.timing.monotonic import monotonic_ms
from core.types.json import JSONDict
from hardware.gpu_inventory.physical_binding import match_gpu_inventory_sources
from hardware.vendors.vendor_types import INTEL_VENDOR

__all__ = ("LevelZeroRoster",)

LOGGER_NAME = "SoAI.hardware.vendors.level_zero_windows"
OPERATION = "hardware.intel.level_zero"


class DeviceProperties(ctypes.Structure):
    _fields_ = (
        ("structure_type", ctypes.c_uint32),
        ("next", ctypes.c_void_p),
        ("device_type", ctypes.c_uint32),
        ("vendor_id", ctypes.c_uint32),
        ("device_id", ctypes.c_uint32),
        ("flags", ctypes.c_uint32),
        ("subdevice_id", ctypes.c_uint32),
        ("clock_rate", ctypes.c_uint32),
        ("maximum_allocation", ctypes.c_uint64),
        ("hardware_contexts", ctypes.c_uint32),
        ("queue_priority", ctypes.c_uint32),
        ("threads_per_unit", ctypes.c_uint32),
        ("simd_width", ctypes.c_uint32),
        ("units_per_subslice", ctypes.c_uint32),
        ("subslices_per_slice", ctypes.c_uint32),
        ("slices", ctypes.c_uint32),
        ("timer_resolution", ctypes.c_uint64),
        ("timestamp_bits", ctypes.c_uint32),
        ("kernel_timestamp_bits", ctypes.c_uint32),
        ("uuid", ctypes.c_ubyte * 16),
        ("name", ctypes.c_char * 256),
    )


class PciProperties(ctypes.Structure):
    _fields_ = (
        ("structure_type", ctypes.c_uint32),
        ("next", ctypes.c_void_p),
        ("domain", ctypes.c_uint32),
        ("bus", ctypes.c_uint32),
        ("device", ctypes.c_uint32),
        ("function", ctypes.c_uint32),
        ("generation", ctypes.c_int32),
        ("width", ctypes.c_int32),
        ("bandwidth", ctypes.c_int64),
    )


def _require_success(status: int) -> None:
    if status != 0:
        raise StateError(f"Level Zero inventory failed with status {status:#x}.")


def _initialize() -> ctypes.CDLL:
    library = load_windows_system_library("ze_loader.dll")
    enumeration = (ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(ctypes.c_void_p))
    library.zeInit.argtypes = [ctypes.c_uint32]
    library.zeDriverGet.argtypes = enumeration
    library.zeDriverGetApiVersion.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
    library.zeDeviceGet.argtypes = [ctypes.c_void_p, *enumeration]
    library.zeDeviceGetProperties.argtypes = [ctypes.c_void_p, ctypes.POINTER(DeviceProperties)]
    library.zeDevicePciGetPropertiesExt.argtypes = [ctypes.c_void_p, ctypes.POINTER(PciProperties)]
    _require_success(library.zeInit(1))
    return library


def _handles(library: ctypes.CDLL, driver: int | None = None) -> list[int]:
    count = ctypes.c_uint32()
    arguments = () if driver is None else (driver,)
    enumerate_handles = library.zeDriverGet if driver is None else library.zeDeviceGet
    _require_success(enumerate_handles(*arguments, ctypes.byref(count), None))
    if count.value > 256:
        raise StateError("Level Zero device count exceeds the inventory limit.")
    handles = (ctypes.c_void_p * count.value)()
    _require_success(enumerate_handles(*arguments, ctypes.byref(count), handles))
    if count.value != len(handles):
        raise StateError("Unstable Level Zero device inventory.")
    result: list[int] = []
    for handle in handles:
        if not handle:
            raise StateError("Invalid Level Zero inventory handle.")
        result.append(handle)
    return result


def _devices(library: ctypes.CDLL) -> list[JSONDict]:
    devices: list[JSONDict] = []
    identifiers: set[UUID] = set()
    for driver in _handles(library):
        version = ctypes.c_uint32()
        status = library.zeDriverGetApiVersion(driver, ctypes.byref(version))
        major, minor = divmod(version.value, 1 << 16)
        api_version = f"{major}.{minor}" if status == 0 and major > 0 else None
        for device in _handles(library, driver):
            properties = DeviceProperties(structure_type=3)
            _require_success(library.zeDeviceGetProperties(device, ctypes.byref(properties)))
            if properties.device_type != 1 or properties.vendor_id != 0x8086:
                continue
            identifier = UUID(bytes=bytes(properties.uuid))
            if not identifier.int or identifier in identifiers:
                raise StateError("Invalid or ambiguous Level Zero device UUID.")
            identifiers.add(identifier)
            pci = PciProperties(structure_type=0x10008)
            _require_success(library.zeDevicePciGetPropertiesExt(device, ctypes.byref(pci)))
            devices.append(
                {
                    "type": INTEL_VENDOR,
                    "device_id": str(identifier),
                    "level_zero_uuid": str(identifier),
                    "api_version": api_version,
                    "integrated": bool(properties.flags & 1),
                    "pci_device_id": f"{properties.device_id:04x}",
                    "pci_bdf_full": f"{pci.domain:04x}:{pci.bus:02x}:{pci.device:02x}.{pci.function}",
                }
            )
    return devices


class LevelZeroRoster:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._library: ctypes.CDLL | None = None
        self._retry_after_ms = 0

    def observe(self, gpus: list[JSONDict]) -> str | None:
        adapters = [entry for entry in gpus if entry.get("type") == INTEL_VENDOR]
        if not adapters or all("level_zero_uuid" in entry for entry in adapters):
            return None
        with self._lock:
            if monotonic_ms() < self._retry_after_ms:
                return None
            try:
                if self._library is None:
                    self._library = _initialize()
                devices = _devices(self._library)
            except (OSError, AttributeError, StateError) as failure:
                self._retry_after_ms = monotonic_ms() + 60_000
                log_handled_exception(
                    get_logger(LOGGER_NAME),
                    failure,
                    message="Intel Level Zero identities are unavailable.",
                    operation=OPERATION,
                    level="debug",
                )
                return None
        versions: set[str | None] = set()
        for index, observed in match_gpu_inventory_sources(adapters, devices).pairs:
            adapter = adapters[index]
            device = devices[observed]
            if (
                adapter.get("pci_vendor_id") == "8086"
                and adapter.get("pci_device_id") == device["pci_device_id"]
                and "level_zero_uuid" not in adapter
            ):
                adapter["level_zero_uuid"] = device["level_zero_uuid"]
                if device["integrated"]:
                    adapter["level_zero_integrated"] = True
                else:
                    version = device["api_version"]
                    versions.add(version if isinstance(version, str) else None)
        return versions.pop() if len(versions) == 1 else None
