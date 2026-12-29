"""SoAI - NVML clock-offset range sanitization [backend/hardware/vendors/nvidia/nvml_clock_offset_sanitize.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.hardware.gpu_control_operation_types import GPUClockConversionUnavailableError
from core.validation.strict_integer import is_strict_int

__all__ = (
    "MAX_PLAUSIBLE_OFFSET_MHZ",
    "resolve_offset_bounds",
    "nvml_clock_offset_scale",
    "resolve_nvml_clock_baseline",
)

MAX_PLAUSIBLE_OFFSET_MHZ = 100000


def _is_plausible_offset(value: int) -> bool:
    return -MAX_PLAUSIBLE_OFFSET_MHZ <= value <= MAX_PLAUSIBLE_OFFSET_MHZ


def resolve_offset_bounds(raw_min: int, raw_max: int) -> tuple[int, int] | None:
    if not is_strict_int(raw_min) or not is_strict_int(raw_max):
        return None
    if not _is_plausible_offset(raw_min) or not _is_plausible_offset(raw_max):
        return None
    if raw_min >= raw_max:
        return None
    return (raw_min, raw_max)


def nvml_clock_offset_scale(domain: int) -> int:
    if not is_strict_int(domain) or domain not in (0, 2):
        raise GPUClockConversionUnavailableError("NVML clock domain is invalid.")
    return 2 if domain == 2 else 1


def resolve_nvml_clock_baseline(
    domain: int, p0_clock: int, current_offset: int, *, automatic: bool = False
) -> int:
    scale = nvml_clock_offset_scale(domain)
    if (
        not is_strict_int(p0_clock)
        or p0_clock <= 0
        or not is_strict_int(current_offset)
        or (not automatic and current_offset % scale != 0)
    ):
        raise GPUClockConversionUnavailableError("NVML clock conversion is not representable.")
    baseline = p0_clock - current_offset // scale if domain == 2 else p0_clock
    if baseline <= 0:
        raise GPUClockConversionUnavailableError("NVML original P0 clock is invalid.")
    return baseline
