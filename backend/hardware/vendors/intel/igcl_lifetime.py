"""SoAI - Owned Intel API lifetime for configured hardware state [backend/hardware/vendors/intel/igcl_lifetime.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from contextlib import ExitStack
from dataclasses import dataclass
from threading import RLock

from core.di.validation import require_dependencies
from core.errors.exception_logging import log_handled_exception
from core.errors.exceptions import StateError, ValidationError
from core.logging.trace import get_logger
from hardware.vendors.intel.igcl_device_context import open_igcl_device_context
from hardware.vendors.intel.igcl_frequency import IgclCoreFrequency, open_igcl_core_frequency
from hardware.vendors.intel.igcl_windows import IgclAdapter, open_igcl_adapter
from hardware.vendors.intel.internal_protocols import IgclNativeContextOpenerProtocol

__all__ = (
    "IgclLifetimeDependencies",
    "IgclLifetime",
)

LOGGER_NAME = "SoAI.hardware.vendors.igcl_lifetime"
OPERATION = "hardware.intel.frequency_limits.acquire"


@dataclass(frozen=True, slots=True)
class IgclLifetimeDependencies:
    adapter_opener: IgclNativeContextOpenerProtocol[IgclAdapter] = open_igcl_adapter
    device_context_opener: IgclNativeContextOpenerProtocol[bool] = open_igcl_device_context
    frequency_opener: IgclNativeContextOpenerProtocol[IgclCoreFrequency] = open_igcl_core_frequency

    def __post_init__(self) -> None:
        require_dependencies(
            owner="IgclLifetimeDependencies",
            adapter_opener=self.adapter_opener,
            device_context_opener=self.device_context_opener,
            frequency_opener=self.frequency_opener,
        )


class IgclLifetime:
    def __init__(self, dependencies: IgclLifetimeDependencies) -> None:
        require_dependencies(owner="IgclLifetime", dependencies=dependencies)
        self.dependencies = dependencies
        self._lock = RLock()
        self._resources = ExitStack()
        self._device_resources = ExitStack()
        self._devices: set[str] = set()
        self._frequency_limits_acquired: set[str] = set()
        self._retained = False
        self._stopped = False
        self._release_unverified = False

    def retain(self, pci_bdf: str) -> None:
        with self._lock:
            if self._stopped:
                raise StateError("Intel native hardware lifetime is stopping.")
            if pci_bdf not in self._devices:
                with ExitStack() as acquisition:
                    if acquisition.enter_context(self.dependencies.device_context_opener(pci_bdf)):
                        self._device_resources.enter_context(acquisition.pop_all())
                        self._devices.add(pci_bdf)
            if not self._retained:
                self._resources.enter_context(self.dependencies.adapter_opener(pci_bdf))
                self._retained = True
            self._acquire_frequency_limits(pci_bdf)

    def _acquire_frequency_limits(self, pci_bdf: str) -> None:
        if pci_bdf in self._frequency_limits_acquired:
            return
        self._frequency_limits_acquired.add(pci_bdf)
        try:
            with self.dependencies.frequency_opener(pci_bdf):
                return
        except (AttributeError, OSError, StateError, ValidationError) as exception:
            log_handled_exception(
                get_logger(LOGGER_NAME),
                exception,
                message="Intel core clock limits are unavailable while the device is awake.",
                operation=OPERATION,
                level="trace",
            )

    def shutdown(self) -> None:
        with self._lock:
            if self._release_unverified:
                raise StateError("Intel native hardware lifetime release remains unverified.")
            self._stopped = True
            self._release_unverified = True
            try:
                self._resources.close()
            finally:
                self._device_resources.close()
            self._retained = False
            self._devices.clear()
            self._frequency_limits_acquired.clear()
            self._release_unverified = False

    def start(self) -> None:
        with self._lock:
            if self._release_unverified:
                raise StateError("Intel native hardware lifetime release remains unverified.")
            self._stopped = False
