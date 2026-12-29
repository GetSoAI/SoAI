"""SoAI - Intel i915 sustained power limit observation and capability [backend/hardware/vendors/intel/i915_power.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.errors.exception_logging import log_handled_exception
from core.errors.exceptions import StateError, ValidationError
from core.hardware.gpu_control_operation_types import GPUControlUnsupportedError
from core.types.json import JSONDict
from core.validation.strict_integer import is_strict_int
from hardware.gpu_capabilities.payloads import update_control_capability_section
from hardware.gpu_inventory.sysfs_metrics import read_sysfs_text
from hardware.vendors.intel.i915_frequency import acquire_i915_physical_card

if TYPE_CHECKING:
    from core.logging.protocols import TraceLogger

__all__ = (
    "MICROWATTS_PER_WATT",
    "I915PowerState",
    "acquire_i915_power_state",
    "apply_i915_power_capability",
    "complete_i915_power_capabilities",
    "record_i915_control_route",
    "resolve_i915_power_default",
)

MICROWATTS_PER_WATT = 1_000_000
_OPERATION = "hardware_intel.i915_power"


@dataclass(frozen=True, slots=True)
class I915PowerState:
    card_directory: str
    sensor_directory: str
    pci_bdf: str
    limit_microwatts: int
    rated_microwatts: int | None
    writable: bool


def acquire_i915_power_state(pci_bdf: str) -> I915PowerState:
    card_directory, device_directory, observed_pci = acquire_i915_physical_card(pci_bdf)
    sensor_directories = _package_sensor_directories(os.path.join(device_directory, "hwmon"))
    if len(sensor_directories) != 1:
        raise GPUControlUnsupportedError("The i915 driver publishes no power limit for this GPU.")
    sensor_directory = sensor_directories[0]
    limit = _read_microwatts(sensor_directory, "power1_max")
    if limit is None:
        raise GPUControlUnsupportedError("The i915 driver reports no active power limit.")
    return I915PowerState(
        card_directory,
        sensor_directory,
        observed_pci,
        limit,
        _read_microwatts(sensor_directory, "power1_rated_max"),
        os.access(os.path.join(sensor_directory, "power1_max"), os.W_OK),
    )


def _package_sensor_directories(root: str) -> tuple[str, ...]:
    if not os.path.isdir(root):
        return ()
    directories = (os.path.join(root, name) for name in sorted(os.listdir(root)))
    return tuple(
        directory
        for directory in directories
        if read_sysfs_text(os.path.join(directory, "name")) == "i915"
        and os.path.isfile(os.path.join(directory, "power1_max"))
    )


def _read_microwatts(directory: str, filename: str) -> int | None:
    text = read_sysfs_text(os.path.join(directory, filename))
    if text is None:
        return None
    if re.fullmatch(r"[0-9]+", text) is None:
        raise ValidationError("The actual i915 power observation is invalid.")
    return int(text) or None


def apply_i915_power_capability(
    gpu_caps: JSONDict, pci_bdf: str, logger: TraceLogger | None
) -> None:
    try:
        state = acquire_i915_power_state(pci_bdf)
    except (OSError, StateError, ValidationError) as exception:
        _log_unavailable(logger, exception)
        return
    current = state.limit_microwatts // MICROWATTS_PER_WATT
    rated = state.rated_microwatts
    default = rated // MICROWATTS_PER_WATT if rated is not None else None
    update_control_capability_section(
        gpu_caps,
        "power_limit_watts",
        {
            "min": 1,
            "max": max(default or 0, current),
            "current": current,
            "default": default,
            "step": 1,
            "supported": state.writable,
            "requires_admin": True,
            "control_backend": "intel_i915" if state.writable else None,
            "numeric_supported": state.writable,
            "auto_supported": state.writable and default is not None,
            "auto_requires_apply": True,
            **({} if state.writable else {"unsupported_reason": "permission_denied"}),
        },
    )
    if state.writable:
        record_i915_control_route(gpu_caps, state.pci_bdf)


def record_i915_control_route(gpu_caps: JSONDict, pci_bdf: str) -> None:
    backends = gpu_caps.get("control_backends")
    available = list(backends) if isinstance(backends, list) else []
    if "intel_i915" not in available:
        available.append("intel_i915")
    gpu_caps["control_backends"] = available
    gpu_caps["pci_bdf_full"] = pci_bdf
    gpu_caps["pci_bdf_observations"] = [pci_bdf]
    gpu_caps.pop("error", None)


def resolve_i915_power_default(
    state: I915PowerState, remember_until_restart: Callable[[str, str], str] | None
) -> int | None:
    if state.rated_microwatts is not None:
        return state.rated_microwatts // MICROWATTS_PER_WATT
    if remember_until_restart is None:
        return None
    configured = state.limit_microwatts // MICROWATTS_PER_WATT
    return int(remember_until_restart(f"i915_power|{state.pci_bdf}", str(configured)))


def complete_i915_power_capabilities(
    capabilities: JSONDict,
    remember_until_restart: Callable[[str, str], str] | None,
    logger: TraceLogger | None,
) -> None:
    for collection in ("gpus", "gpus_by_device_id"):
        entries = capabilities.get(collection)
        if not isinstance(entries, dict):
            continue
        for entry in entries.values():
            section = entry.get("power_limit_watts") if isinstance(entry, dict) else None
            if not isinstance(entry, dict) or not isinstance(section, dict):
                continue
            pci_bdf, current = entry.get("pci_bdf_full"), section.get("current")
            if (
                section.get("control_backend") != "intel_i915"
                or section.get("default") is not None
                or not isinstance(pci_bdf, str)
                or not is_strict_int(current)
            ):
                continue
            try:
                default = resolve_i915_power_default(
                    acquire_i915_power_state(pci_bdf), remember_until_restart
                )
            except (OSError, StateError, ValidationError, ValueError) as exception:
                _log_unavailable(logger, exception)
                continue
            if default is not None:
                section.update(
                    {"max": max(default, current), "default": default, "auto_supported": True}
                )


def _log_unavailable(logger: TraceLogger | None, exception: Exception) -> None:
    if logger is not None and not isinstance(exception, GPUControlUnsupportedError):
        log_handled_exception(
            logger,
            exception,
            message="i915 power limit capability is unavailable.",
            operation=_OPERATION,
            level="trace",
        )
