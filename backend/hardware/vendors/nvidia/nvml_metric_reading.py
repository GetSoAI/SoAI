"""SoAI - NVIDIA NVML metric read operations [backend/hardware/vendors/nvidia/nvml_metric_reading.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import ctypes
from collections.abc import Callable
from typing import TYPE_CHECKING

from core.errors.exception_logging import log_handled_exception
from core.errors.recoverable_exceptions import RECOVERABLE_EXCEPTIONS
from core.imports.availability import module_available
from core.timing.epoch import epoch_ms
from hardware.vendors.nvidia.internal_protocols import (
    NvmlErrorValueProtocol,
    NvmlPowerSampleModuleProtocol,
)

if TYPE_CHECKING:
    from core.logging.protocols import TraceLogger

__all__ = (
    "is_nvml_error_not_supported",
    "is_nvml_facility_absent",
    "read_nvidia_metric_value",
    "read_recent_power_milliwatts",
)

OPERATION = "hardware.nvidia.nvml_metric_reading.read_metric"
MAXIMUM_POWER_SAMPLE_AGE_MS = 5000


pynvml_module_ref = None
if module_available("pynvml"):
    import pynvml

    pynvml_module_ref = pynvml


def is_nvml_error_not_supported(exception: Exception) -> bool:
    active_pynvml_module = pynvml_module_ref
    if active_pynvml_module is None or not isinstance(exception, NvmlErrorValueProtocol):
        return False
    try:
        error_not_supported: int = active_pynvml_module.NVML_ERROR_NOT_SUPPORTED
    except AttributeError:
        return False
    return exception.value == error_not_supported


def is_nvml_facility_absent(exception: Exception) -> bool:
    if is_nvml_error_not_supported(exception):
        return True
    active_pynvml_module = pynvml_module_ref
    if active_pynvml_module is None or not isinstance(exception, NvmlErrorValueProtocol):
        return False
    try:
        function_not_found: int = active_pynvml_module.NVML_ERROR_FUNCTION_NOT_FOUND
    except AttributeError:
        return False
    return exception.value == function_not_found


def read_nvidia_metric_value(
    reader: Callable[[], int | None],
    metric_name: str,
    device_index: int,
    *,
    logger: TraceLogger,
) -> int | None:
    active_pynvml_module = pynvml_module_ref
    if active_pynvml_module is None:
        return None
    try:
        return reader()
    except active_pynvml_module.NVMLError as exception:
        if not is_nvml_error_not_supported(exception):
            logger.trace(
                "Could not read %s for GPU %s: %s",
                metric_name,
                device_index,
                str(exception),
            )
        return None
    except RECOVERABLE_EXCEPTIONS as exception:
        log_handled_exception(
            logger,
            exception,
            message="Failed to read NVIDIA metric (non-critical).",
            operation=OPERATION,
            details={"device_index": device_index, "metric": metric_name},
            level="trace",
        )
        return None


def read_recent_power_milliwatts(handle: ctypes.c_void_p) -> int | None:
    active_pynvml_module = pynvml_module_ref
    if not isinstance(active_pynvml_module, NvmlPowerSampleModuleProtocol):
        return None
    oldest_microseconds = (epoch_ms() - MAXIMUM_POWER_SAMPLE_AGE_MS) * 1000
    try:
        value_type, samples = active_pynvml_module.nvmlDeviceGetSamples(
            handle, active_pynvml_module.NVML_TOTAL_POWER_SAMPLES, oldest_microseconds
        )
    except active_pynvml_module.NVMLError:
        return None
    if value_type != active_pynvml_module.NVML_VALUE_TYPE_UNSIGNED_INT or not samples:
        return None
    return samples[-1].sampleValue.uiVal
