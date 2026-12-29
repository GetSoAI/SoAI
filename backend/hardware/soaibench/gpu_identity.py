"""SoAI - SoAIBench GPU identity extraction [backend/hardware/soaibench/gpu_identity.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.errors.exceptions import ValidationError
from core.hardware.gpu_model_catalog import (
    resolve_catalog_model,
    resolve_catalog_submission_identity,
    resolve_catalog_vendor,
)
from core.hardware.soaibench_persistence import SOAIBENCH_GPU_HISTORY_IDENTITY_FIELDS
from core.types.json_value import coerce_json_dict_or_empty
from hardware.control_snapshots import find_gpu_entry
from hardware.gpu_inventory.identity import (
    normalize_identity_index,
    normalize_model_key,
    optional_identity_text,
    snapshot_gpu_entries,
    uuid_from_device_id,
)
from hardware.soaibench.types import SoAIBenchGpuIdentity
from hardware.vendors.vendor_metadata import resolve_driver_version

if TYPE_CHECKING:
    from core.hardware.gpu_physical_identity import GPUPhysicalDevice
    from core.types.json import JSONDict, JSONValue

__all__ = (
    "identity_from_payload",
    "opencl_target_identity",
    "identity_payload",
    "identity_payload_for_history",
    "resolve_gpu_identity",
)


def resolve_gpu_identity(snapshot: JSONDict, device_id: str) -> SoAIBenchGpuIdentity:
    gpu = find_gpu_entry(snapshot, device_id)
    if gpu is None:
        raise ValidationError(f"GPU inventory is unavailable for {device_id}.")
    name, model_key, vendor = _model_identity(gpu)
    raw_name = optional_identity_text(gpu.get("reported_name")) or optional_identity_text(
        gpu.get("name")
    )
    driver_version = (
        optional_identity_text(gpu.get("native_driver_version"))
        or optional_identity_text(gpu.get("driver_version"))
        or optional_identity_text(gpu.get("driver"))
        or _driver_version(snapshot, vendor)
        or optional_identity_text(gpu.get("display_driver_version"))
    )
    device_id_value = optional_identity_text(gpu.get("device_id"))
    if device_id_value is None:
        raise ValidationError("GPU inventory canonical identity is unavailable.")
    return SoAIBenchGpuIdentity(
        device_id=device_id_value,
        gpu_name=name,
        gpu_model_key=model_key,
        vendor=vendor,
        driver_version=driver_version,
        gpu_uuid=(
            optional_identity_text(gpu.get("level_zero_uuid"))
            or optional_identity_text(gpu.get("uuid"))
            or optional_identity_text(gpu.get("gpu_uuid"))
            or uuid_from_device_id(device_id_value)
        ),
        pci_bdf=optional_identity_text(gpu.get("pci_bdf_full"))
        or optional_identity_text(gpu.get("pci_bdf"))
        or optional_identity_text(gpu.get("pci_bus_id")),
        kernel_driver=optional_identity_text(gpu.get("kernel_driver")),
        operating_system=_operating_system(snapshot, gpu),
        gpu_index=normalize_identity_index(gpu.get("index")),
        raw_gpu_name=raw_name,
        raw_gpu_model_key=optional_identity_text(gpu.get("gpu_model_key"))
        or normalize_model_key(raw_name),
        raw_vendor=_observed_vendor(gpu),
    )


def identity_payload(identity: SoAIBenchGpuIdentity) -> JSONDict:
    return {
        "device_id": identity.device_id,
        "gpu_name": identity.gpu_name,
        "gpu_model_key": identity.gpu_model_key,
        "vendor": identity.vendor,
        "driver_version": identity.driver_version,
        "gpu_uuid": identity.gpu_uuid,
        "pci_bdf": identity.pci_bdf,
        "kernel_driver": identity.kernel_driver,
        "os": identity.operating_system,
        "gpu_index": identity.gpu_index,
        "raw_gpu_name": identity.raw_gpu_name,
        "raw_gpu_model_key": identity.raw_gpu_model_key,
        "raw_vendor": identity.raw_vendor,
    }


def identity_payload_for_history(snapshot: JSONDict, identity: SoAIBenchGpuIdentity) -> JSONDict:
    payload = identity_payload(identity)
    del payload["gpu_model_key"]
    payload["gpu_model_keys"] = (
        _recorded_model_keys(identity)
        if _model_key_is_unique_in_snapshot(snapshot, identity.gpu_model_key)
        else []
    )
    return payload


def identity_from_payload(payload: JSONDict) -> SoAIBenchGpuIdentity:
    if set(payload) != {
        *SOAIBENCH_GPU_HISTORY_IDENTITY_FIELDS,
        "kernel_driver",
        "os",
        "raw_gpu_name",
        "raw_gpu_model_key",
        "raw_vendor",
    }:
        raise ValidationError("SoAI Bench GPU identity fields are invalid.")
    device_id = optional_identity_text(payload.get("device_id"))
    if device_id is None:
        raise ValidationError("SoAI Bench GPU device identity is invalid.")
    return SoAIBenchGpuIdentity(
        device_id=device_id,
        gpu_name=optional_identity_text(payload.get("gpu_name")),
        gpu_model_key=optional_identity_text(payload.get("gpu_model_key")),
        vendor=optional_identity_text(payload.get("vendor")),
        driver_version=optional_identity_text(payload.get("driver_version")),
        gpu_uuid=optional_identity_text(payload.get("gpu_uuid")),
        pci_bdf=optional_identity_text(payload.get("pci_bdf")),
        kernel_driver=optional_identity_text(payload.get("kernel_driver")),
        operating_system=optional_identity_text(payload.get("os")),
        gpu_index=normalize_identity_index(payload.get("gpu_index")),
        raw_gpu_name=optional_identity_text(payload.get("raw_gpu_name")),
        raw_gpu_model_key=optional_identity_text(payload.get("raw_gpu_model_key")),
        raw_vendor=optional_identity_text(payload.get("raw_vendor")),
    )


def _observed_vendor(gpu: JSONDict) -> str | None:
    return optional_identity_text(gpu.get("type")) or optional_identity_text(gpu.get("vendor"))


def _model_identity(gpu: JSONDict) -> tuple[str | None, str | None, str | None]:
    name = optional_identity_text(gpu.get("name"))
    vendor = _observed_vendor(gpu)
    model_key = optional_identity_text(gpu.get("gpu_model_key")) or normalize_model_key(name)
    model = resolve_catalog_submission_identity(name, model_key, vendor).model
    if model is None:
        return name, model_key, resolve_catalog_vendor(vendor) or vendor
    return model.name, model.model_key, model.vendor


def _recorded_model_keys(identity: SoAIBenchGpuIdentity) -> list[JSONValue]:
    recorded = {identity.gpu_model_key, identity.raw_gpu_model_key}
    model = resolve_catalog_model(None, identity.gpu_model_key, identity.vendor)
    if model is not None:
        recorded.update(normalize_model_key(alias) for alias in model.aliases)
    return [*sorted(key for key in recorded if key is not None)]


def _driver_version(snapshot: JSONDict, vendor: str | None) -> str | None:
    gpu_payload = coerce_json_dict_or_empty(snapshot.get("gpu"))
    drivers = gpu_payload.get("compute_drivers")
    if not isinstance(drivers, dict):
        return None
    return resolve_driver_version(drivers, vendor) if vendor is not None else None


def _operating_system(snapshot: JSONDict, gpu: JSONDict) -> str | None:
    gpu_operating_system = optional_identity_text(gpu.get("os"))
    if gpu_operating_system is not None:
        return gpu_operating_system
    os_payload = coerce_json_dict_or_empty(snapshot.get("os"))
    return optional_identity_text(os_payload.get("system"))


def _model_key_is_unique_in_snapshot(snapshot: JSONDict, model_key: str | None) -> bool:
    if model_key is None:
        return False
    matches = 0
    for gpu in snapshot_gpu_entries(snapshot):
        if _model_identity(gpu)[1] == model_key:
            matches += 1
    return matches == 1


def opencl_target_identity(target: GPUPhysicalDevice) -> SoAIBenchGpuIdentity:
    return SoAIBenchGpuIdentity(
        target.device_id,
        None,
        None,
        target.vendor,
        None,
        target.identity.uuid,
        target.identity.pci_bdf_full,
        None,
        None,
        None,
    )
