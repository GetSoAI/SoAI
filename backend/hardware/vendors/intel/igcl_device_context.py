"""SoAI - Physical Intel device residency for native monitoring [backend/hardware/vendors/intel/igcl_device_context.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import ctypes
from collections.abc import Generator
from contextlib import contextmanager

from core.errors.exception_logging import log_handled_exception
from core.errors.exceptions import StateError
from core.logging.trace import get_logger
from hardware.soaibench.device_matching import match_opencl_device
from hardware.soaibench.errors import SoAIBenchUnsupported
from hardware.soaibench.opencl_bindings import (
    OpenCLBindings,
    check_opencl_result,
    create_opencl_context,
)
from hardware.soaibench.opencl_devices import enumerate_opencl_gpu_devices_for_bindings
from hardware.soaibench.opencl_loader import load_opencl_library
from hardware.soaibench.types import SoAIBenchGpuIdentity

__all__ = ("open_igcl_device_context",)

LOGGER_NAME = "SoAI.hardware.vendors.igcl_device_context"
OPERATION = "hardware.intel.device_context.acquire"


@contextmanager
def open_igcl_device_context(pci_bdf: str) -> Generator[bool]:
    identity = SoAIBenchGpuIdentity(
        device_id=pci_bdf,
        gpu_name=None,
        gpu_model_key=None,
        vendor="intel",
        driver_version=None,
        gpu_uuid=None,
        pci_bdf=pci_bdf,
        kernel_driver=None,
        operating_system="Windows",
        gpu_index=None,
    )
    try:
        bindings = OpenCLBindings(load_opencl_library())
        match = match_opencl_device(
            identity, enumerate_opencl_gpu_devices_for_bindings(bindings, identity)
        )
        if match.match_basis not in ("pci_bdf", "pci_bdf_preferred_platform"):
            raise SoAIBenchUnsupported(
                "opencl_device_identity_unavailable",
                "Intel device residency requires PCI identity.",
            )
        context = create_opencl_context(bindings, match.device.device_handle)
    except (SoAIBenchUnsupported, OSError) as exception:
        log_handled_exception(
            get_logger(LOGGER_NAME),
            exception,
            message="Optional Intel native device residency is unavailable.",
            operation=OPERATION,
            level="trace",
        )
        yield False
        return
    try:
        yield True
    finally:
        try:
            check_opencl_result(
                int(bindings.library.clReleaseContext(ctypes.c_void_p(context))),
                "opencl_context_release_failed",
                "Intel native device context release failed.",
            )
        except SoAIBenchUnsupported as exception:
            raise StateError(
                "Intel native device residency release is unverified.", cause=exception
            ) from exception
