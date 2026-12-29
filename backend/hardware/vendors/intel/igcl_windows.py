"""SoAI - Windows Intel control library ABI and physical power sessions [backend/hardware/vendors/intel/igcl_windows.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import ctypes
from contextlib import contextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.errors.exceptions import StateError, ValidationError
from core.hardware.gpu_control_operation_types import GPUControlUnsupportedError
from core.hardware.gpu_identity_normalization import normalize_observed_full_pci_bdf
from core.system.windows_ctypes import (
    load_windows_system_library,
    windows_system_library_is_installed,
)
from hardware.vendors.intel.igcl_overclock_types import IgclOverclockProperties

if TYPE_CHECKING:
    from collections.abc import Generator

    type PowerValue = tuple[int, int | None]

__all__ = (
    "IgclAdapter",
    "IgclPowerDevice",
    "IgclPowerLimits",
    "IgclPowerReadUnavailableError",
    "open_igcl_adapter",
    "open_igcl_power_device",
    "read_igcl_overclock_properties",
    "require_igcl_success",
)


_CONTROL_LIBRARY = "ControlLib.dll"
_UNSUPPORTED_FEATURE = 0x4000000A


class IgclPowerReadUnavailableError(StateError):
    __slots__ = ()


class IgclInit(ctypes.Structure):
    _fields_ = (
        ("size", ctypes.c_uint32),
        ("version", ctypes.c_uint8),
        ("application_version", ctypes.c_uint32),
        ("flags", ctypes.c_uint32),
        ("supported_version", ctypes.c_uint32),
        ("application_id", ctypes.c_uint32 * 4),
    )


class IgclPciAddress(ctypes.Structure):
    _fields_ = (
        ("size", ctypes.c_uint32),
        ("version", ctypes.c_uint8),
        ("domain", ctypes.c_uint32),
        ("bus", ctypes.c_uint32),
        ("device", ctypes.c_uint32),
        ("function", ctypes.c_uint32),
    )


class IgclPciSpeed(ctypes.Structure):
    _fields_ = (
        ("size", ctypes.c_uint32),
        ("version", ctypes.c_uint8),
        ("generation", ctypes.c_int32),
        ("width", ctypes.c_int32),
        ("maximum_bandwidth", ctypes.c_int64),
    )


class IgclPciProperties(ctypes.Structure):
    _fields_ = (
        ("size", ctypes.c_uint32),
        ("version", ctypes.c_uint8),
        ("address", IgclPciAddress),
        ("maximum_speed", IgclPciSpeed),
        ("bar_supported", ctypes.c_uint8),
        ("bar_enabled", ctypes.c_uint8),
    )


class IgclPowerProperties(ctypes.Structure):
    _fields_ = (
        ("size", ctypes.c_uint32),
        ("version", ctypes.c_uint8),
        ("can_control", ctypes.c_uint8),
        ("default", ctypes.c_int32),
        ("minimum", ctypes.c_int32),
        ("maximum", ctypes.c_int32),
    )


class IgclSustainedLimit(ctypes.Structure):
    _fields_ = (
        ("enabled", ctypes.c_uint8),
        ("milliwatts", ctypes.c_int32),
        ("interval_ms", ctypes.c_int32),
    )


class IgclBurstLimit(ctypes.Structure):
    _fields_ = (("enabled", ctypes.c_uint8), ("milliwatts", ctypes.c_int32))


class IgclPowerLimits(ctypes.Structure):
    _fields_ = (
        ("size", ctypes.c_uint32),
        ("version", ctypes.c_uint8),
        ("sustained", IgclSustainedLimit),
        ("burst", IgclBurstLimit),
        ("peak_ac_milliwatts", ctypes.c_int32),
        ("peak_dc_milliwatts", ctypes.c_int32),
    )


@dataclass(frozen=True, slots=True)
class IgclAdapter:
    library: ctypes.CDLL
    handle: int


@dataclass(frozen=True, slots=True)
class IgclPowerDevice:
    library: ctypes.CDLL
    domain: int
    minimum_watts: int
    maximum_watts: int
    default_watts: int
    step_watts: int

    def read_limits(self) -> IgclPowerLimits:
        limits = IgclPowerLimits(size=ctypes.sizeof(IgclPowerLimits))
        status = self.library.ctlPowerGetLimits(self.domain, ctypes.byref(limits))
        if status == 0x40000007:
            raise IgclPowerReadUnavailableError(
                "The Intel power reading resource became unavailable.",
                operation="igcl.power_read",
                details={"native_status": status},
            )
        require_igcl_success(status, "igcl.power_read")
        if limits.sustained.enabled not in (0, 1) or limits.burst.enabled not in (0, 1):
            raise StateError("Intel driver returned an invalid configured power mode.")
        return limits

    def write_limits(self, limits: IgclPowerLimits, desired: tuple[PowerValue, ...]) -> None:
        sustained, interval, burst, peak_ac, peak_dc = desired
        limits.sustained = IgclSustainedLimit(1, sustained[0], interval[0])
        limits.burst = IgclBurstLimit(int(burst[1] == 1), burst[0])
        limits.peak_ac_milliwatts = peak_ac[0]
        limits.peak_dc_milliwatts = peak_dc[0]
        require_igcl_success(
            self.library.ctlPowerSetLimits(self.domain, ctypes.byref(limits)), "igcl.power_write"
        )


def require_igcl_success(status: int, operation: str) -> None:
    if status != 0:
        failure = GPUControlUnsupportedError if status == _UNSUPPORTED_FEATURE else StateError
        raise failure(
            f"Intel Graphics Control Library operation failed (0x{status:08x}).",
            operation=operation,
            details={"native_status": status},
        )


def _bind_library(library: ctypes.CDLL) -> None:
    handle = ctypes.c_void_p
    enumerator = (handle, ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(handle))
    declarations = (
        (library.ctlInit, (ctypes.POINTER(IgclInit), ctypes.POINTER(handle))),
        (library.ctlClose, (handle,)),
        (library.ctlEnumerateDevices, enumerator),
        (library.ctlPciGetProperties, (handle, ctypes.POINTER(IgclPciProperties))),
    )
    for function, argument_types in declarations:
        function.argtypes = argument_types
        function.restype = ctypes.c_uint32


def _bind_power_library(library: ctypes.CDLL) -> None:
    handle = ctypes.c_void_p
    declarations = (
        (
            library.ctlEnumPowerDomains,
            (handle, ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(handle)),
        ),
        (library.ctlPowerGetProperties, (handle, ctypes.POINTER(IgclPowerProperties))),
        (library.ctlPowerGetLimits, (handle, ctypes.POINTER(IgclPowerLimits))),
        (library.ctlPowerSetLimits, (handle, ctypes.POINTER(IgclPowerLimits))),
    )
    for function, argument_types in declarations:
        function.argtypes = argument_types
        function.restype = ctypes.c_uint32


def _read_adapter_pci(library: ctypes.CDLL, adapter: int) -> str | None:
    properties = IgclPciProperties(
        size=ctypes.sizeof(IgclPciProperties),
        address=IgclPciAddress(size=ctypes.sizeof(IgclPciAddress)),
        maximum_speed=IgclPciSpeed(size=ctypes.sizeof(IgclPciSpeed)),
    )
    if library.ctlPciGetProperties(adapter, ctypes.byref(properties)) != 0:
        return None
    address = properties.address
    return normalize_observed_full_pci_bdf(
        f"{address.domain:04x}:{address.bus:02x}:{address.device:02x}.{address.function:x}"
    )


def _power_domain(library: ctypes.CDLL, adapter: int) -> int:
    count = ctypes.c_uint32()
    require_igcl_success(
        library.ctlEnumPowerDomains(adapter, ctypes.byref(count), None), "igcl.power_count"
    )
    if count.value == 0:
        raise GPUControlUnsupportedError("Intel driver reports no power domain for this GPU.")
    if count.value != 1:
        raise StateError("Intel adapter does not provide one identifiable configured power domain.")
    domains = (ctypes.c_void_p * 1)()
    require_igcl_success(
        library.ctlEnumPowerDomains(adapter, ctypes.byref(count), domains), "igcl.power_domain"
    )
    domain = domains[0]
    if count.value != 1 or domain is None:
        raise StateError("Intel power domain changed during acquisition.")
    properties = IgclPowerProperties(size=ctypes.sizeof(IgclPowerProperties))
    require_igcl_success(
        library.ctlPowerGetProperties(domain, ctypes.byref(properties)), "igcl.power_properties"
    )
    if properties.can_control != 1:
        raise GPUControlUnsupportedError(
            "Intel driver does not authorize control of the physical power domain."
        )
    return domain


def read_igcl_overclock_properties(
    library: ctypes.CDLL, adapter: int
) -> IgclOverclockProperties | None:
    if ctypes.sizeof(IgclOverclockProperties) != 440:
        raise ValidationError("Intel Windows overclock structures violate their native ABI.")
    library.ctlOverclockGetProperties.argtypes = (
        ctypes.c_void_p,
        ctypes.POINTER(IgclOverclockProperties),
    )
    library.ctlOverclockGetProperties.restype = ctypes.c_uint32
    properties = IgclOverclockProperties(size=ctypes.sizeof(IgclOverclockProperties), version=1)
    status = library.ctlOverclockGetProperties(adapter, ctypes.byref(properties))
    if status == _UNSUPPORTED_FEATURE:
        return None
    require_igcl_success(status, "igcl.overclock_range")
    return properties


def _configured_power_device(library: ctypes.CDLL, adapter: int) -> IgclPowerDevice:
    domain = _power_domain(library, adapter)
    properties = read_igcl_overclock_properties(library, adapter)
    if properties is None:
        raise GPUControlUnsupportedError(
            "Intel driver does not provide power overclock constraints."
        )
    power = properties.power_limit
    bounds = tuple(
        float(value) for value in (power.minimum, power.maximum, power.default, power.step)
    )
    if (
        properties.supported != 1
        or (power.supported, power.relative, power.unit) != (1, 0, 4)
        or not all(value.is_integer() for value in bounds)
    ):
        raise StateError(
            "Intel driver does not provide integral absolute power constraints in watts."
        )
    minimum, maximum, default, step = (int(value) for value in bounds)
    if not (0 < minimum < maximum <= 2_147_483 and minimum <= default <= maximum and step > 0):
        raise ValidationError("Intel driver reported contradictory power constraints.")
    if (default - minimum) % step:
        raise ValidationError("Intel power default does not align with the configured step.")
    return IgclPowerDevice(library, domain, minimum, maximum, default, step)


@contextmanager
def open_igcl_power_device(pci_bdf: str) -> Generator[IgclPowerDevice]:
    if ctypes.sizeof(IgclPowerLimits) != 36:
        raise ValidationError("Intel Windows power structures violate their native ABI.")
    with open_igcl_adapter(pci_bdf) as adapter:
        _bind_power_library(adapter.library)
        yield _configured_power_device(adapter.library, adapter.handle)


@contextmanager
def open_igcl_adapter(pci_bdf: str) -> Generator[IgclAdapter]:
    canonical = normalize_observed_full_pci_bdf(pci_bdf)
    if not canonical:
        raise ValidationError("Intel control requires an exact physical PCI address.")
    if (ctypes.sizeof(IgclInit), ctypes.sizeof(IgclPciProperties)) != (36, 64):
        raise ValidationError("Intel Windows adapter structures violate their native ABI.")
    try:
        library = load_windows_system_library(_CONTROL_LIBRARY)
    except FileNotFoundError as exception:
        if windows_system_library_is_installed(_CONTROL_LIBRARY):
            raise
        raise GPUControlUnsupportedError(
            "The installed Intel graphics driver provides no control library."
        ) from exception
    _bind_library(library)
    owner = ctypes.c_void_p()
    request = IgclInit(size=ctypes.sizeof(IgclInit), application_version=0x10001, flags=1)
    require_igcl_success(
        library.ctlInit(ctypes.byref(request), ctypes.byref(owner)), "igcl.initialize"
    )
    if owner.value is None:
        raise StateError("Intel control library did not return a session.")
    try:
        count = ctypes.c_uint32()
        require_igcl_success(
            library.ctlEnumerateDevices(owner, ctypes.byref(count), None), "igcl.adapter_count"
        )
        if not 0 < count.value <= 128:
            raise StateError("Intel control library returned an unavailable device inventory.")
        capacity = count.value
        handles = (ctypes.c_void_p * capacity)()
        require_igcl_success(
            library.ctlEnumerateDevices(owner, ctypes.byref(count), handles), "igcl.adapters"
        )
        if count.value > capacity:
            raise ValidationError("Intel control adapter inventory exceeds its acquired capacity.")
        matching = [
            handle
            for handle in handles[: count.value]
            if handle is not None and _read_adapter_pci(library, handle) == canonical
        ]
        if len(matching) != 1:
            raise StateError(
                "Intel control library did not identify one matching physical adapter."
            )
        yield IgclAdapter(library, matching[0])
    finally:
        status = library.ctlClose(owner)
        if status != 1:
            require_igcl_success(status, "igcl.close")
