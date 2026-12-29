"""SoAI - Strict DRM uevent and primary-node observations [backend/hardware/gpu_inventory/drm_physical_observations.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os

from core.errors.exceptions import StateError, ValidationError
from core.filesystem.open_files import open_text
from core.hardware.gpu_identity_normalization import normalize_observed_full_pci_bdf

__all__ = ("parse_drm_uevent", "read_drm_primary_node", "read_drm_driver_binding")


def read_drm_driver_binding(
    device_directory: str, pci_bdf: str, driver: str, vendor_id: str
) -> dict[str, str]:
    canonical = normalize_observed_full_pci_bdf(pci_bdf)
    if not canonical:
        raise ValidationError("DRM acquisition requires its complete physical PCI locator.")
    with open_text(os.path.join(device_directory, "uevent"), encoding="utf-8") as handle:
        fields = parse_drm_uevent(handle.read(4096))
    if (
        fields.get("DRIVER") != driver
        or fields.get("PCI_ID", "").split(":")[0].lower() != vendor_id
        or normalize_observed_full_pci_bdf(fields.get("PCI_SLOT_NAME", "")) != canonical
        or os.path.basename(os.path.realpath(os.path.join(device_directory, "driver"))) != driver
    ):
        raise ValidationError("DRM acquisition contradicts its physical driver binding.")
    return fields


def parse_drm_uevent(raw: str) -> dict[str, str]:
    facts: dict[str, str] = {}
    for line in raw.splitlines():
        key, separator, value = line.partition("=")
        if not separator or not key or key in facts or not value or value != value.strip():
            raise ValidationError("DRM uevent grammar is invalid.", details={"raw_uevent": raw})
        facts[key] = value
    if not facts:
        raise ValidationError("DRM uevent response is empty.")
    return facts


def read_drm_primary_node(device_directory: str) -> tuple[str, tuple[int, int]]:
    candidates: list[tuple[str, tuple[int, int]]] = []
    directory = os.path.join(device_directory, "drm")
    for name in os.listdir(directory):
        if not name.startswith("card") or not name[4:].isdigit():
            continue
        with open_text(os.path.join(directory, name, "dev"), encoding="ascii") as handle:
            numbers = handle.read(64).strip().split(":")
        if len(numbers) != 2 or not all(number.isdigit() for number in numbers):
            raise ValidationError("DRM primary device number is invalid.")
        candidates.append((name, (int(numbers[0]), int(numbers[1]))))
    if len(candidates) != 1:
        raise StateError("DRM primary physical node is unavailable or ambiguous.")
    return candidates[0]
