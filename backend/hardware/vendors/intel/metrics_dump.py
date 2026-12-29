"""SoAI - Physically joined XPU-SMI metrics [backend/hardware/vendors/intel/metrics_dump.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.hardware.device_identity import create_device_id
from core.hardware.gpu_physical_identity import GPUPhysicalBindingState
from core.validation.numbers import coerce_optional_float_from_json
from hardware.gpu_inventory.memory_metrics import memory_percent_used
from hardware.gpu_inventory.physical_binding import match_gpu_inventory_sources
from hardware.vendors.intel.commands import IntelReadState

if TYPE_CHECKING:
    from core.types.json import JSONDict, JSONValue


__all__ = ("apply_intel_metrics_dump",)


def _observed_metric_identity(value: JSONValue) -> JSONValue:
    return None if value == "N/A" else value


def _sample_identity(device_id: int, metrics: JSONDict) -> JSONDict:
    uuid = _observed_metric_identity(metrics.get("uuid"))
    pci_bdf = _observed_metric_identity(metrics.get("pci.bus_id"))
    locator = uuid if isinstance(uuid, str) else pci_bdf
    return {
        "type": "intel",
        "device_id": (
            create_device_id("gpu", f"intel-{locator}") if isinstance(locator, str) else None
        ),
        "vendor_id": device_id,
        "uuid": uuid,
        "pci_bdf_full": pci_bdf,
    }


def _nonnegative_metric(value: JSONValue) -> float | None:
    numeric = coerce_optional_float_from_json(value)
    return numeric if numeric is not None and numeric >= 0 else None


def _project_metrics(metrics: JSONDict) -> JSONDict:
    total = _nonnegative_metric(metrics.get("memory.total"))
    used = _nonnegative_metric(metrics.get("memory.used"))
    utilization = _nonnegative_metric(metrics.get("utilization.gpu"))
    return {
        "memory_total_mb": int(total) if total is not None else None,
        "memory_used_mb": int(used) if used is not None else None,
        "percent_used": (
            memory_percent_used(used, total)
            if used is not None and total is not None and 0 <= used <= total and total > 0
            else None
        ),
        "temperature": coerce_optional_float_from_json(metrics.get("temperature.gpu")),
        "utilization": utilization if utilization is not None and utilization <= 100 else None,
        "power_draw_watts": _nonnegative_metric(metrics.get("power.draw")),
        "power_limit_watts": _nonnegative_metric(metrics.get("power.limit")),
        "core_clock_mhz": _nonnegative_metric(metrics.get("clocks.current.graphics")),
        "mem_clock_mhz": _nonnegative_metric(metrics.get("clocks.current.memory")),
    }


def apply_intel_metrics_dump(gpus: list[JSONDict], samples: dict[int, JSONDict]) -> None:
    source_ids = tuple(samples)
    sample_identities = [
        _sample_identity(device_id, samples[device_id]) for device_id in source_ids
    ]
    joins = match_gpu_inventory_sources(gpus, sample_identities)
    samples_by_gpu_index = dict(joins.pairs)
    for gpu_index, (gpu, binding) in enumerate(zip(gpus, joins.baseline_results, strict=True)):
        if gpu.get("telemetry_unavailable_reason") == "device_recovery_required":
            continue
        sample_index = samples_by_gpu_index.get(gpu_index)
        if sample_index is None:
            gpu["telemetry_unavailable_reason"] = (
                IntelReadState.MALFORMED_RESPONSE.value
                if binding.state
                in (
                    GPUPhysicalBindingState.IDENTITY_CONFLICT,
                    GPUPhysicalBindingState.INVALID_RESPONSE,
                )
                else IntelReadState.UNSUPPORTED_DEVICE.value
            )
            continue
        device_id = source_ids[sample_index]
        if gpu.get("vendor_id") != device_id:
            gpu["telemetry_unavailable_reason"] = IntelReadState.MALFORMED_RESPONSE.value
            continue
        projected = _project_metrics(samples[device_id])
        if all(value is None for value in projected.values()):
            gpu["telemetry_unavailable_reason"] = IntelReadState.UNSUPPORTED_DEVICE.value
            continue
        gpu.update(projected)
        gpu["telemetry_available"] = True
        gpu["telemetry_unavailable_reason"] = None
