"""SoAI - Physical Intel snapshot sensors and bounded counter deltas [backend/hardware/vendors/intel/igcl_telemetry.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import ctypes
import math
from dataclasses import dataclass

from core.errors.exceptions import ValidationError
from core.types.json import JSONDict
from core.validation.strict_numbers import require_finite_float_strict
from hardware.vendors.intel.igcl_telemetry_types import (
    IgclPowerTelemetry,
    IgclTelemetryItem,
)
from hardware.vendors.intel.igcl_windows import open_igcl_adapter, require_igcl_success

__all__ = (
    "IgclTelemetrySample",
    "read_igcl_telemetry",
)


@dataclass(frozen=True, slots=True)
class IgclTelemetrySample:
    metrics: JSONDict
    timestamp: float | None
    gpu_energy: float | None
    card_energy: float | None
    activity: float | None

    def observed_metrics(self, previous: IgclTelemetrySample | None) -> JSONDict:
        metrics = dict(self.metrics)
        if previous is None or self.timestamp is None or previous.timestamp is None:
            return metrics
        elapsed = self.timestamp - previous.timestamp
        if not 0 < elapsed <= 30:
            return metrics
        energy, before_energy = self.card_energy, previous.card_energy
        if energy is None and before_energy is None:
            energy, before_energy = self.gpu_energy, previous.gpu_energy
        if energy is not None and before_energy is not None and energy >= before_energy:
            power = (energy - before_energy) / elapsed
            if math.isfinite(power):
                metrics["power_draw_watts"] = power
        if (
            self.activity is not None
            and previous.activity is not None
            and 0 <= self.activity - previous.activity <= elapsed
        ):
            metrics["utilization"] = 100 * (self.activity - previous.activity) / elapsed
        return metrics


def _measurement(item: IgclTelemetryItem, unit: int, *, minimum: float = 0) -> float | None:
    if item.supported not in (0, 1):
        raise ValidationError("Intel telemetry support flag is invalid.")
    if item.supported == 0:
        return None
    if item.unit != unit or not 0 <= item.type <= 9:
        raise ValidationError("Intel telemetry units or numeric type are invalid.")
    values: tuple[float, ...] = (
        item.value.int8,
        item.value.uint8,
        item.value.int16,
        item.value.uint16,
        item.value.int32,
        item.value.uint32,
        item.value.int64,
        item.value.uint64,
        item.value.float32,
        item.value.float64,
    )
    value: float = values[item.type]
    require_finite_float_strict(value, error_message="Intel telemetry measurement must be finite.")
    if value < minimum:
        raise ValidationError("Intel telemetry measurement is outside its physical range.")
    return value


def read_igcl_telemetry(pci_bdf: str) -> IgclTelemetrySample:
    if ctypes.sizeof(IgclPowerTelemetry) != 1024:
        raise ValidationError("Intel telemetry structures violate their native ABI.")
    with open_igcl_adapter(pci_bdf) as adapter:
        function = adapter.library.ctlPowerTelemetryGet
        function.argtypes = (ctypes.c_void_p, ctypes.POINTER(IgclPowerTelemetry))
        function.restype = ctypes.c_uint32
        native = IgclPowerTelemetry(size=ctypes.sizeof(IgclPowerTelemetry), version=1)
        require_igcl_success(function(adapter.handle, ctypes.byref(native)), "igcl.telemetry_read")
    if native.size != ctypes.sizeof(IgclPowerTelemetry) or native.version != 1:
        raise ValidationError("Intel telemetry response has an invalid ABI identity.")
    metrics: JSONDict = {}
    for field, value in (
        ("temperature", _measurement(native.gpu_temperature, 5, minimum=-273.15)),
        ("core_clock_mhz", _measurement(native.gpu_clock, 0)),
        ("mem_clock_mhz", _measurement(native.vram_clock, 0)),
    ):
        if value is not None:
            metrics[field] = value
    fans = tuple(speed for item in native.fan_speed if (speed := _measurement(item, 9)) is not None)
    if fans:
        metrics["fan_speed_rpm"] = max(fans)
    return IgclTelemetrySample(
        metrics=metrics,
        timestamp=_measurement(native.timestamp, 7),
        gpu_energy=_measurement(native.gpu_energy, 6),
        card_energy=_measurement(native.card_energy, 6),
        activity=_measurement(native.global_activity, 7),
    )
