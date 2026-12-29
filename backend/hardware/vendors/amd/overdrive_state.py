"""SoAI - AMDGPU OverDrive sysfs state parsing [backend/hardware/vendors/amd/overdrive_state.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.errors.exceptions import StateError, ValidationError
from core.filesystem.open_files import open_text
from core.hardware.gpu_identity_normalization import normalize_observed_full_pci_bdf
from core.hardware.gpu_physical_identity import GPUInventoryReadState
from hardware.gpu_inventory.identity import normalize_pci_bdf
from hardware.vendors.amd.overdrive_observations import (
    AmdOverdriveObservation,
    parse_amd_overdrive_observation,
)

if TYPE_CHECKING:
    from core.types.json import JSONDict

__all__ = (
    "AMDGPU_OVERDRIVE_BACKEND",
    "AmdgpuOverdrivePaths",
    "AmdgpuOverdriveProbeResult",
    "build_amdgpu_overdrive_capabilities",
    "resolve_amdgpu_overdrive_paths",
)

AMDGPU_OVERDRIVE_BACKEND = "amd_overdrive"


@dataclass(frozen=True, slots=True)
class AmdgpuOverdrivePaths:
    device_dir: str
    overdrive_path: str
    performance_level_path: str


@dataclass(frozen=True, slots=True)
class AmdgpuOverdriveProbeResult:
    state: GPUInventoryReadState
    reason_code: str | None
    payload: JSONDict | None
    failure: Exception | None


def resolve_amdgpu_overdrive_paths(pci_bdf: str | None) -> AmdgpuOverdrivePaths | None:
    normalized_bdf = normalize_observed_full_pci_bdf(pci_bdf) if isinstance(pci_bdf, str) else None
    if not normalized_bdf:
        return None
    try:
        sys_drm_path = _sys_drm_path()
        card_names = sorted(os.listdir(sys_drm_path))
    except FileNotFoundError:
        return None
    candidates: list[AmdgpuOverdrivePaths] = []
    for card_name in card_names:
        if not card_name.startswith("card"):
            continue
        device_dir = os.path.join(sys_drm_path, card_name, "device")
        try:
            with open_text(os.path.join(device_dir, "uevent"), encoding="utf-8") as handle:
                uevent_text = handle.read()
        except FileNotFoundError:
            continue
        identity: dict[str, str] = {}
        for line in uevent_text.splitlines():
            key, separator, value = line.partition("=")
            if separator:
                if key in identity:
                    raise ValidationError(
                        "AMDGPU sysfs physical identity contains duplicate fields."
                    )
                identity[key] = value
        if normalized_bdf != normalize_observed_full_pci_bdf(identity.get("PCI_SLOT_NAME", "")):
            continue
        if identity.get("PCI_ID", "").split(":")[0].casefold() != "1002":
            continue
        overdrive_path = os.path.join(device_dir, "pp_od_clk_voltage")
        performance_level_path = os.path.join(device_dir, "power_dpm_force_performance_level")
        if os.path.exists(overdrive_path):
            candidates.append(
                AmdgpuOverdrivePaths(
                    device_dir=device_dir,
                    overdrive_path=overdrive_path,
                    performance_level_path=performance_level_path,
                )
            )
    if len(candidates) > 1:
        raise StateError("AMDGPU OverDrive physical device relationship is ambiguous.")
    return candidates[0] if candidates else None


def _sys_drm_path() -> str:
    return os.path.join(os.sep, "sys", "class", "drm")


def build_amdgpu_overdrive_capabilities(pci_bdf: str | None) -> AmdgpuOverdriveProbeResult:
    try:
        paths = resolve_amdgpu_overdrive_paths(pci_bdf)
        if paths is None:
            return AmdgpuOverdriveProbeResult(
                GPUInventoryReadState.RUNTIME_UNAVAILABLE, "overdrive_unavailable", None, None
            )
        with open_text(paths.overdrive_path, encoding="utf-8") as handle:
            output = handle.read()
        if not output.strip():
            raise ValidationError("AMDGPU OverDrive returned empty native state.")
        observed = parse_amd_overdrive_observation(output, paths.overdrive_path)
    except FileNotFoundError as exception:
        return AmdgpuOverdriveProbeResult(
            GPUInventoryReadState.RUNTIME_UNAVAILABLE, "device_disappeared", None, exception
        )
    except OSError as exception:
        return AmdgpuOverdriveProbeResult(
            GPUInventoryReadState.QUERY_FAILED,
            (
                "permission_denied"
                if isinstance(exception, PermissionError)
                else "overdrive_query_failed"
            ),
            None,
            exception,
        )
    except (StateError, ValidationError) as exception:
        return AmdgpuOverdriveProbeResult(
            GPUInventoryReadState.INVALID_RESPONSE, "overdrive_invalid", None, exception
        )
    capabilities: JSONDict = {
        "overdrive_pci_bdf": normalize_pci_bdf(pci_bdf) if isinstance(pci_bdf, str) else None,
        "pci_bdf_full": pci_bdf,
        "pci_bdf_observations": [pci_bdf],
    }
    for field, capability_key in (("core_clock", "core_clock_mhz"), ("mem_clock", "mem_clock_mhz")):
        section = _clock_capability(observed, field)
        if section is not None:
            capabilities[capability_key] = section
    return AmdgpuOverdriveProbeResult(GPUInventoryReadState.OBSERVED, None, capabilities, None)


def _clock_capability(observed: AmdOverdriveObservation, field: str) -> JSONDict | None:
    levels = observed.sclk_levels if field == "core_clock" else observed.mclk_levels
    offset = observed.core_offset if field == "core_clock" else None
    if offset is None and not levels:
        return None
    limits = observed.adjustable_range(field)
    return {
        "supported": limits is not None,
        "numeric_supported": limits is not None,
        "auto_supported": limits is not None and offset is not None,
        "min": limits[0] if limits is not None else None,
        "max": limits[1] if limits is not None else None,
        "default": 0 if offset is not None else None,
        "current": offset if offset is not None else levels[-1][1],
        "step": 1,
        "requires_admin": True,
        "control_backend": AMDGPU_OVERDRIVE_BACKEND if limits is not None else None,
        "unsupported_reason": None if limits is not None else "native_control_unavailable",
        "auto_requires_apply": True,
        "levels": [{"level": level, "mhz": value} for level, value in levels],
    }
