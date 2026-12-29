"""SoAI - Actual legacy AUTO goals and protected native facility planning [backend/hardware/gpu_tuning/startup_legacy_planning.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.errors.exceptions import StateError, ValidationError
from core.hardware.gpu_control_operation_types import (
    GPUClockCombinationUnsupportedError,
    GPUControlPreflightRejection,
)
from core.hardware.gpu_physical_identity import GPUInventoryReadState, GPUPhysicalDevice
from core.hardware.gpu_recovery_records import (
    GPUOriginalObservationState,
    GPURecoveryRecord,
    GPUStartupLegacyRecoveryRecord,
    GPUStartupRecoveryRecord,
)
from core.hardware.gpu_settings_contract import (
    GPU_CLOCK_SETTING_FIELDS,
    GPU_DIRECT_SETTING_FIELDS,
)
from core.logging.protocols import TraceLogger
from core.system.protocols import CommandExecutorProtocol
from core.types.json import JSONDict
from hardware.gpu_inventory.display_adapters import classify_display_adapter
from hardware.gpu_tuning.control_recovery_records import recovery_member_key
from hardware.gpu_tuning.service_dependencies import GpuServiceDependencies
from hardware.gpu_tuning.startup_recorded_facilities import acquire_recorded_startup_facilities
from hardware.gpu_tuning.startup_scope_accounting import same_startup_physical_device
from hardware.gpu_tuning.startup_scope_types import (
    GPULegacyResetDevicePlan,
    GPULegacyResetRoster,
    GPUStartupFacilityScope,
)
from hardware.gpu_tuning.vendor_backend_apply import prepare_vendor_backend_settings
from hardware.vendors.amd.sysfs_telemetry import read_radeon_control_facilities

__all__ = ("plan_gpu_legacy_reset_device",)

_FIELDS = GPU_DIRECT_SETTING_FIELDS
_CONTROL_ROUTES = (
    ("nvapi", "nvidia_nvapi"),
    ("nvml", "nvidia_nvml"),
    ("nvidia_settings", "nvidia_settings"),
    ("amd_adl", "amd_adl"),
    ("amd_smi", "amd_smi"),
    ("amd_overdrive", "amd_overdrive"),
    ("intel_igcl", "intel_igcl"),
    ("intel_igcl_frequency", "intel_igcl_frequency"),
    ("intel_xpum", "intel_xpum"),
    ("intel_i915", "intel_i915"),
)


def plan_gpu_legacy_reset_device(
    target: GPUPhysicalDevice,
    *,
    executor: CommandExecutorProtocol,
    logger: TraceLogger,
    gpu_services: GpuServiceDependencies,
    operation_id: str,
    rosters: tuple[GPULegacyResetRoster, ...],
    initial_records: tuple[
        GPURecoveryRecord | GPUStartupRecoveryRecord | GPUStartupLegacyRecoveryRecord, ...
    ],
) -> GPULegacyResetDevicePlan:
    facilities = list(
        acquire_recorded_startup_facilities(target, executor, logger, gpu_services, initial_records)
    )
    protected_fields = {facility.field for facility in facilities}
    routes = _available_routes(target, rosters)
    selected: dict[str, JSONDict] = {}
    radeon_facilities: dict[str, bool] | None = None

    def scope_facility(
        backend: str,
        field: str,
        state: GPUOriginalObservationState,
        reason: str | None,
        record: GPURecoveryRecord | None = None,
        member_backend: str | None = None,
    ) -> GPUStartupFacilityScope:
        return GPUStartupFacilityScope(
            target,
            backend,
            field,
            tuple(
                recovery_member_key(member)
                for member in (record.members if record is not None else ())
                if member.field == field and member_backend in (None, member.backend)
            ),
            state,
            reason,
        )

    def prepare(
        grouped: dict[str, JSONDict],
    ) -> GPURecoveryRecord | GPUControlPreflightRejection:
        settings: JSONDict = {
            field: value for group in grouped.values() for field, value in group.items()
        }
        return prepare_vendor_backend_settings(
            executor=executor,
            logger=logger,
            nvidia_settings_controller=gpu_services.nvidia_settings_controller,
            gpu_services=gpu_services,
            target=target,
            operation_id=operation_id,
            normalized_settings=settings,
            requested_modes={field: "auto" for field in settings},
            grouped_settings=grouped,
            clock_control_types=None,
        )

    if (
        target.vendor == "amd"
        and target.platform_driver == "radeon"
        and target.identity.pci_bdf_full is not None
    ):
        try:
            radeon_facilities = read_radeon_control_facilities(target.identity.pci_bdf_full)
        except (OSError, StateError, ValidationError):
            radeon_facilities = None
    planned: dict[str, GPUStartupFacilityScope] = {}
    for field in _FIELDS:
        if field in protected_fields or (
            field in planned and planned[field].state == GPUOriginalObservationState.OBSERVED
        ):
            continue
        if target.platform_driver == "radeon":
            unsupported = radeon_facilities is not None and radeon_facilities[field] is False
            planned[field] = scope_facility(
                "radeon",
                field,
                (
                    GPUOriginalObservationState.UNSUPPORTED
                    if unsupported
                    else GPUOriginalObservationState.UNAVAILABLE
                ),
                (
                    "radeon_native_field_unsupported"
                    if unsupported
                    else "radeon_reset_authority_unavailable"
                ),
            )
            continue
        evidence: tuple[str, str] | None = None
        unproved = _has_unread_route(target, field, rosters)
        for backend in routes:
            if not _route_controls_field(backend, field):
                continue
            fixed_reason = _fixed_unsupported_reason(backend, field)
            if fixed_reason is not None:
                evidence = evidence or (backend, fixed_reason)
                continue
            settings: JSONDict = {field: "auto"}
            candidate = prepare({backend: settings})
            if (
                isinstance(candidate, GPUControlPreflightRejection)
                and candidate.code == GPUClockCombinationUnsupportedError.code
                and protected_fields.isdisjoint(GPU_CLOCK_SETTING_FIELDS)
            ):
                settings = {clock_field: "auto" for clock_field in GPU_CLOCK_SETTING_FIELDS}
                candidate = prepare({backend: settings})
            if isinstance(candidate, GPURecoveryRecord):
                for group in selected.values():
                    for covered in settings:
                        group.pop(covered, None)
                selected[backend] = {**selected.get(backend, {}), **settings}
                for covered in settings:
                    planned[covered] = scope_facility(
                        candidate.members[0].backend or backend,
                        covered,
                        GPUOriginalObservationState.OBSERVED,
                        None,
                        candidate,
                    )
                break
            if candidate.control_unsupported:
                evidence = evidence or (backend, candidate.code)
            else:
                unproved = True
        else:
            if evidence is not None and not unproved:
                planned[field] = scope_facility(
                    evidence[0], field, GPUOriginalObservationState.UNSUPPORTED, evidence[1]
                )
            elif _unsupported_platform_controls(target, gpu_services, initial_records):
                planned[field] = scope_facility(
                    "platform",
                    field,
                    GPUOriginalObservationState.UNSUPPORTED,
                    "platform_control_route_unsupported",
                )
            else:
                planned[field] = scope_facility(
                    routes[0] if routes else target.vendor,
                    field,
                    GPUOriginalObservationState.UNAVAILABLE,
                    (
                        "i915_original_frequency_authority_unavailable"
                        if routes == ("intel_i915",) and field == "core_clock"
                        else "native_automatic_original_or_target_unavailable"
                    ),
                )
    facilities.extend(planned.values())
    selected = {backend: settings for backend, settings in selected.items() if settings}
    if not selected:
        if {facility.field for facility in facilities}.issuperset(_FIELDS) and all(
            facility.state
            in (GPUOriginalObservationState.OBSERVED, GPUOriginalObservationState.UNSUPPORTED)
            for facility in facilities
        ):
            return GPULegacyResetDevicePlan(target, tuple(facilities), None, None)
        return GPULegacyResetDevicePlan(
            target,
            tuple(facilities),
            None,
            GPUControlPreflightRejection(
                "native_query_failed",
                (
                    "i915 core clock recovery requires its recorded original minimum and maximum frequencies. Preserve the recovery evidence and repair the missing original authority before retrying control recovery."
                    if any(
                        facility.reason_code == "i915_original_frequency_authority_unavailable"
                        for facility in facilities
                    )
                    else "The uncovered native automatic goal is unavailable."
                ),
            ),
        )
    captured = prepare(selected)
    if isinstance(captured, GPUControlPreflightRejection):
        return GPULegacyResetDevicePlan(target, tuple(facilities), None, captured)
    if protected_fields.intersection(member.field for member in captured.members):
        return GPULegacyResetDevicePlan(
            target,
            tuple(facilities),
            None,
            GPUControlPreflightRejection(
                "native_query_failed", "Automatic setup overlaps recorded native authority."
            ),
        )
    for captured_backend, field in dict.fromkeys(
        (member.backend, member.field) for member in captured.members
    ):
        facility = scope_facility(
            captured_backend or target.vendor,
            field,
            GPUOriginalObservationState.OBSERVED,
            None,
            captured,
            captured_backend,
        )
        positions = [index for index, existing in enumerate(facilities) if existing.field == field]
        if positions:
            facilities[positions[0]] = facility
        else:
            facilities.append(facility)
    return GPULegacyResetDevicePlan(target, tuple(facilities), captured, None)


def _available_routes(
    target: GPUPhysicalDevice, rosters: tuple[GPULegacyResetRoster, ...]
) -> tuple[str, ...]:
    observed = {
        row.backend
        for row in rosters
        if row.vendor == target.vendor
        and row.state == GPUInventoryReadState.OBSERVED
        and any(same_startup_physical_device(target, peer) for peer in row.devices)
    }
    return tuple(route for native, route in _CONTROL_ROUTES if native in observed)


def _route_controls_field(route: str, field: str) -> bool:
    if route == "amd_smi":
        return field not in GPU_CLOCK_SETTING_FIELDS
    return route != "nvidia_settings" or field != "power_limit"


def _fixed_unsupported_reason(route: str, field: str) -> str | None:
    if route == "intel_i915" and field != "core_clock":
        return "i915_legacy_reset_unavailable"
    if route == "intel_igcl_frequency" or (route == "intel_igcl" and field != "power_limit"):
        return "intel_igcl_legacy_reset_unavailable"
    return None


def _has_unread_route(
    target: GPUPhysicalDevice, field: str, rosters: tuple[GPULegacyResetRoster, ...]
) -> bool:
    for native, route in _CONTROL_ROUTES:
        if not _route_controls_field(route, field) or (
            _fixed_unsupported_reason(route, field) is not None
        ):
            continue
        for roster in rosters:
            if (roster.vendor, roster.backend) != (target.vendor, native):
                continue
            if roster.state == GPUInventoryReadState.RUNTIME_UNAVAILABLE:
                if native in ("nvml", "nvapi"):
                    return True
            elif roster.state != GPUInventoryReadState.OBSERVED:
                return True
    return False


def _unsupported_platform_controls(
    target: GPUPhysicalDevice,
    services: GpuServiceDependencies,
    initial_records: tuple[
        GPURecoveryRecord | GPUStartupRecoveryRecord | GPUStartupLegacyRecoveryRecord, ...
    ],
) -> bool:
    path = target.identity.native_device_path
    if (
        target.vendor == "intel"
        and services.nvidia_nvml_gate.runtime_platform.is_macos
        and path is not None
        and path.startswith("darwin:ioreg:IOService:/")
        and target.platform_driver == "IOPCIDevice"
    ):
        return not any(record.device_id == target.device_id for record in initial_records)
    if classify_display_adapter(target.vendor, "", target.platform_driver) is not None:
        return True
    if target.vendor != "unknown" or path is None or not path.startswith("linux:"):
        return False
    compatible_prefixes = {
        "vc4-drm": ("brcm,bcm2835-vc4", "brcm,bcm2711-vc5"),
        "kgsl-3d": ("qcom,kgsl-3d0",),
        "kgsl": ("qcom,kgsl-3d0",),
        "msm_drm": ("qcom,sde-kms",),
    }
    if target.platform_driver not in compatible_prefixes:
        return False
    return any(
        value in compatible_prefixes[target.platform_driver] for value in target.platform_compatible
    )
