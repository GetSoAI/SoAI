"""SoAI - Exact catalog model names for observed GPUs [backend/hardware/gpu_inventory/model_names.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import math
from functools import lru_cache
from typing import TYPE_CHECKING

from core.hardware.gpu_model_catalog import resolve_catalog_model, resolve_catalog_model_name
from core.validation.strings import coerce_optional_trimmed_str
from hardware.gpu_inventory.memory_metrics import gpu_capacity_is_current

if TYPE_CHECKING:
    from core.types.json import JSONDict

__all__ = ("apply_catalog_model_names",)


def apply_catalog_model_names(entries: list[JSONDict]) -> None:
    for entry in entries:
        name = coerce_optional_trimmed_str(entry.get("name"))
        vendor = coerce_optional_trimmed_str(entry.get("type"))
        if name is None or vendor is None:
            continue
        is_database_name = name == entry.get("pci_database_name")
        if not is_database_name and _named_model(name, vendor) is not None:
            continue
        model_name = _hardware_model(_hardware_ids(entry), vendor) or _named_model(name, vendor)
        if model_name is not None and model_name != name:
            entry["reported_name"] = name
            entry["name"] = model_name


def _hardware_ids(entry: JSONDict) -> tuple[str, ...]:
    vendor_id = coerce_optional_trimmed_str(entry.get("pci_vendor_id"))
    device_id = coerce_optional_trimmed_str(entry.get("pci_device_id"))
    if vendor_id is None or device_id is None:
        return ()
    hardware_id = f"PCI\\VEN_{vendor_id}&DEV_{device_id}"
    identifiers = [hardware_id]
    revision = coerce_optional_trimmed_str(entry.get("pci_revision"))
    if revision is not None:
        identifiers.insert(0, f"{hardware_id}&REV_{revision}")
    memory_total_mb = entry.get("memory_total_mb")
    if (
        isinstance(memory_total_mb, int | float)
        and memory_total_mb > 0
        and gpu_capacity_is_current(entry)
    ):
        identifiers.append(f"{hardware_id} ({math.ceil(memory_total_mb / 1024)}GB)")
    return tuple(identifiers)


@lru_cache(maxsize=128)
def _hardware_model(hardware_ids: tuple[str, ...], vendor: str) -> str | None:
    for hardware_id in hardware_ids:
        model = resolve_catalog_model(hardware_id, None, vendor)
        if model is not None:
            return model.name
    return None


@lru_cache(maxsize=128)
def _named_model(name: str, vendor: str) -> str | None:
    model = resolve_catalog_model_name(name, vendor)
    return model.name if model is not None else None
