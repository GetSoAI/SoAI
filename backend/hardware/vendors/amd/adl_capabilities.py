"""SoAI - ADL per-field control quantities and native range validation [backend/hardware/vendors/amd/adl_capabilities.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from core.errors.exception_logging import log_handled_exception
from core.errors.exceptions import StateError, ValidationError
from core.errors.unexpected_exceptions import HANDLED_RUNTIME_EXCEPTIONS
from core.hardware.gpu_control_operation_types import GPUControlUnsupportedError
from core.hardware.gpu_identity_normalization import (
    observed_pci_bdf_conflicts,
)
from core.hardware.gpu_physical_identity import (
    GPUPhysicalBindingState,
    GPUPhysicalDevice,
)
from core.types.json import JSONDict
from hardware.gpu_capabilities.payloads import (
    build_default_gpu_capabilities,
    mark_all_control_capabilities_unsupported,
    normalize_gpu_control_capabilities,
)
from hardware.gpu_inventory.physical_binding import resolve_gpu_physical_binding
from hardware.vendors.amd.adl_field_controls import ADL_CONTROL_FIELDS, read_adl_field
from hardware.vendors.amd.adl_legacy_queries import read_adl_performance, read_adl_thermal_fans
from hardware.vendors.amd.adl_observations import AdlControlObservation
from hardware.vendors.amd.adl_physical_inventory import acquire_adl_physical_devices
from hardware.vendors.amd.adl_session import AdlOlderOverdriveError, AdlOverdriveUnsupportedError

if TYPE_CHECKING:
    from core.logging.protocols import TraceLogger
    from hardware.vendors.amd.adl_observations import AdlAdapterObservation
    from hardware.vendors.amd.adl_session import AdlRuntime, AdlSession


OPERATION_HARDWARE_AMD_ADL_CAPABILITIES = "hardware.amd.adl.capabilities"


__all__ = (
    "bind_adl_controls",
    "project_adl_control_ranges",
    "sync_get_adl_capabilities",
)


def project_adl_control_ranges(observation: AdlControlObservation) -> JSONDict:
    ranges: JSONDict = {}
    for field, capability_key in ADL_CONTROL_FIELDS:
        try:
            control = read_adl_field(observation, field)
        except StateError:
            ranges[capability_key] = {"supported": False, "reason": "unsupported"}
        except ValidationError:
            ranges[capability_key] = {"supported": False, "reason": "probe_failed"}
        else:
            section: JSONDict = {
                "min": control.minimum,
                "max": control.maximum,
                "default": control.default,
                "current": control.configured,
                "unit": control.unit,
            }
            if control.automatic is not None:
                section["mode"] = "auto" if control.automatic else "manual"
            ranges[capability_key] = section
    return ranges


def _read_adapter_controls(
    session: AdlSession, adapter: AdlAdapterObservation
) -> AdlControlObservation:
    try:
        return session.read_controls(adapter)
    except AdlOverdriveUnsupportedError as exception:
        performance = (
            read_adl_performance(session, adapter)
            if isinstance(exception, AdlOlderOverdriveError)
            else None
        )
        fans = read_adl_thermal_fans(session, adapter)
        if performance is None and not fans:
            raise
        return AdlControlObservation(adapter, 0, (), (), performance, fans)


def bind_adl_controls(session: AdlSession, target: GPUPhysicalDevice) -> AdlControlObservation:
    if target.vendor != "amd" or target.identity.windows_pnp_instance_id is None:
        raise ValidationError("ADL control requires its independent actual Windows PNP authority.")
    selected: JSONDict = {
        "device_id": target.device_id,
        "type": target.vendor,
        "uuid": target.identity.uuid,
        "pci_bdf_full": target.identity.pci_bdf_full,
        "windows_pnp_instance_id": target.identity.windows_pnp_instance_id,
        "pci_bdf_observations": list(target.pci_bdf_observations),
    }
    roster = acquire_adl_physical_devices(session)
    candidates: list[JSONDict] = [
        {
            "device_id": row.device.device_id,
            "type": "amd",
            "windows_pnp_instance_id": row.device.identity.windows_pnp_instance_id,
            "pci_bdf_observations": list(row.device.pci_bdf_observations),
            "vendor_id": row.device.vendor_index,
        }
        for row in roster
    ]
    binding = resolve_gpu_physical_binding(selected, candidates)
    if binding.state != GPUPhysicalBindingState.BOUND or binding.device is None:
        raise StateError("ADL selected actual physical adapter relation is unavailable.")
    physical = tuple(
        row
        for row in roster
        if row.device.identity.windows_pnp_instance_id == target.identity.windows_pnp_instance_id
    )
    if len(physical) != 1:
        raise ValidationError("ADL selected physical fleet relation is ambiguous.")
    observations: list[AdlControlObservation] = []
    unsupported: dict[str | int, GPUControlUnsupportedError] = {}
    for adapter in physical[0].adapters:
        try:
            observations.append(_read_adapter_controls(session, adapter))
        except GPUControlUnsupportedError as exception:
            if exception.code not in unsupported:
                unsupported[exception.code] = exception
    if any(
        observed_pci_bdf_conflicts(actual, recorded)
        for actual in physical[0].device.pci_bdf_observations
        for recorded in target.pci_bdf_observations
    ):
        raise ValidationError(
            "ADL native adapter locator contradicts frozen physical observations."
        )
    if roster != acquire_adl_physical_devices(session):
        raise StateError("ADL physical fleet changed during configured control observation.")
    if not observations and len(unsupported) == 1:
        raise next(iter(unsupported.values()))
    if not observations or len(observations) != len(physical[0].adapters):
        raise StateError("ADL physical aliases lack consistent control support.")
    canonical = observations[0]
    if any(replace(row, adapter=canonical.adapter) != canonical for row in observations):
        raise StateError("ADL physical aliases report conflicting native control state.")
    return canonical


def sync_get_adl_capabilities(
    logger: TraceLogger | None,
    selected: JSONDict | None,
    runtime: AdlRuntime | None,
) -> JSONDict:
    payload = build_default_gpu_capabilities("AMD GPU")
    payload["control_backends"] = []
    if selected is None or runtime is None:
        return mark_all_control_capabilities_unsupported(payload, "tool_missing", force=True)
    try:
        binding = resolve_gpu_physical_binding(selected, [selected])
        if binding.state != GPUPhysicalBindingState.BOUND or binding.device is None:
            raise ValidationError("ADL capability selection has no unique physical authority.")
        with runtime.session() as session:
            observation = bind_adl_controls(session, binding.device)
            ranges = project_adl_control_ranges(observation)
    except AdlOverdriveUnsupportedError:
        return mark_all_control_capabilities_unsupported(payload, "unsupported", force=True)
    except HANDLED_RUNTIME_EXCEPTIONS as exception:
        if logger is not None:
            log_handled_exception(
                logger,
                exception,
                message="ADL optional control capabilities are unavailable.",
                operation=OPERATION_HARDWARE_AMD_ADL_CAPABILITIES,
                level="trace",
            )
        return mark_all_control_capabilities_unsupported(payload, "probe_failed", force=True)
    payload["windows_pnp_instance_id"] = binding.device.identity.windows_pnp_instance_id
    payload["pci_bdf_observations"] = list(binding.device.pci_bdf_observations)
    payload["control_binding_state"] = GPUPhysicalBindingState.BOUND.value
    payload["control_binding_reason"] = None
    for capability_key, section in ranges.items():
        if not isinstance(section, dict):
            raise ValidationError("ADL control projection lost its typed native quantity.")
        if "min" in section:
            section.update(
                {
                    "supported": True,
                    "requires_admin": True,
                    "control_backend": "amd_adl",
                    "auto_requires_apply": True,
                    "unsupported_reason": None,
                }
            )
            payload["control_backends"] = ["amd_adl"]
        else:
            section["unsupported_reason"] = section.pop("reason")
        payload[capability_key] = section
    return normalize_gpu_control_capabilities(payload, None, enforce_backend=False)
