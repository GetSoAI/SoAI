"""SoAI - Intel Windows physical sustained power control and recovery [backend/hardware/vendors/intel/igcl_power.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from contextlib import ExitStack, contextmanager
from typing import TYPE_CHECKING, Literal

from core.errors.exceptions import StateError, ValidationError
from core.errors.unexpected_exceptions import HANDLED_RUNTIME_EXCEPTIONS
from core.hardware.gpu_control_operation_types import GPUControlPreflightRejection
from core.hardware.gpu_control_types import (
    GPUControlMemberInvocation,
    GPUControlMemberResult,
    GPUPreparedControl,
    NativeMemberObservation,
)
from core.hardware.gpu_physical_identity import GPUPhysicalDevice
from core.hardware.gpu_recovery_records import GPURecoveryMember, GPURecoveryRecord
from core.runtime.platform import get_runtime_platform
from core.validation.strict_integer import is_strict_int
from core.validation.strict_numbers import require_positive_int_strict
from hardware.gpu_tuning.control_recovery_records import (
    create_observed_recovery_member,
    create_prepared_recovery_record,
    recovery_member_key,
    require_record_target,
)
from hardware.gpu_tuning.native_control_results import (
    build_native_member_result,
    build_native_query_failure_invocation,
)
from hardware.vendors.intel.igcl_actuator_results import build_igcl_actuator_results
from hardware.vendors.intel.igcl_windows import (
    IgclPowerDevice,
    IgclPowerLimits,
    IgclPowerReadUnavailableError,
    open_igcl_power_device,
)

if TYPE_CHECKING:
    from collections.abc import Generator

    from core.concurrency.protocols import CancellationTokenProtocol
    from core.hardware.protocols import GPUControlRecoveryProtocol
    from core.types.json import JSONDict
    from hardware.vendors.intel.igcl_windows import PowerValue

    type PowerGoal = Literal["requested", "original"]

__all__ = (
    "invoke_igcl_prepared_member",
    "preflight_igcl_power",
    "prepare_igcl_power",
    "read_igcl_power",
    "read_igcl_power_footprint",
)

POWER_ENDPOINTS = (
    ("sustained", "mW"),
    ("sustained_interval", "ms"),
    ("burst", "mW"),
    ("peak_ac", "mW"),
    ("peak_dc", "mW"),
)


@contextmanager
def _observe_power_limits(pci_bdf: str) -> Generator[tuple[IgclPowerDevice, IgclPowerLimits]]:
    with ExitStack() as session:
        for attempt in range(3):
            try:
                device = session.enter_context(open_igcl_power_device(pci_bdf))
                limits = device.read_limits()
            except IgclPowerReadUnavailableError:
                session.close()
                if attempt == 2:
                    raise
                continue
            yield device, limits
            return


def _require_native_goal(device: IgclPowerDevice, milliwatts: int) -> None:
    if not device.minimum_watts * 1000 <= milliwatts <= device.maximum_watts * 1000 or (
        milliwatts - device.minimum_watts * 1000
    ) % (device.step_watts * 1000):
        raise ValidationError("Intel sustained power conflicts with its configured native bounds.")


def _power_values(limits: IgclPowerLimits) -> tuple[PowerValue, ...]:
    return (
        (limits.sustained.milliwatts, limits.sustained.enabled),
        (limits.sustained.interval_ms, None),
        (limits.burst.milliwatts, limits.burst.enabled),
        (limits.peak_ac_milliwatts, None),
        (limits.peak_dc_milliwatts, None),
    )


def _require_enabled_limits(device: IgclPowerDevice, limits: IgclPowerLimits) -> None:
    if limits.sustained.enabled != 1:
        raise StateError("Intel driver does not expose an enabled sustained power limit.")
    _require_native_goal(device, limits.sustained.milliwatts)


def read_igcl_power(pci_bdf: str) -> JSONDict:
    with _observe_power_limits(pci_bdf) as (device, limits):
        _require_enabled_limits(device, limits)
        return {
            "min": device.minimum_watts,
            "max": device.maximum_watts,
            "default": device.default_watts,
            "current": limits.sustained.milliwatts // 1000,
            "step": device.step_watts,
            "supported": True,
            "requires_admin": True,
            "control_backend": "intel_igcl",
            "numeric_supported": True,
            "auto_supported": True,
            "auto_requires_apply": True,
        }


def prepare_igcl_power(
    *,
    target: GPUPhysicalDevice,
    operation_id: str,
    requested_settings: JSONDict,
    requested_modes: JSONDict,
) -> GPURecoveryRecord:
    pci_bdf = _require_physical_target(target)
    if set(requested_settings) != {"power_limit"} or set(requested_modes) != {"power_limit"}:
        raise ValidationError("Intel Windows power preparation requires its exact user field.")
    request, mode = requested_settings["power_limit"], requested_modes["power_limit"]
    with _observe_power_limits(pci_bdf) as (device, limits):
        _require_enabled_limits(device, limits)
        original = _power_values(limits)
        if mode == "auto" and request == "auto":
            requested_watts = device.default_watts
        elif mode == "manual":
            requested_watts = require_positive_int_strict(
                request, error_message="Intel Windows power requires a positive watt value."
            )
        else:
            raise ValidationError(
                "Intel Windows sustained power conflicts with the requested mode."
            )
        _require_native_goal(device, requested_watts * 1000)
    members = tuple(
        create_observed_recovery_member(
            field="power_limit",
            member_id=endpoint,
            backend="intel_igcl",
            native_unit=unit,
            domain_id=None,
            pstate_id=None,
            original_value=value,
            original_mode=native_mode,
            requested_value=requested_watts * 1000 if endpoint == "sustained" else value,
            requested_mode=native_mode,
        )
        for (endpoint, unit), (value, native_mode) in zip(POWER_ENDPOINTS, original, strict=True)
    )
    return create_prepared_recovery_record(
        operation_id=operation_id,
        target=target,
        backend="intel_igcl",
        requested_settings=requested_settings,
        requested_modes=requested_modes,
        requested_units={"power_limit": "W"},
        members=members,
    )


def _require_physical_target(target: GPUPhysicalDevice) -> str:
    pci_bdf = target.identity.pci_bdf_full
    if not get_runtime_platform().is_windows or target.vendor != "intel" or pci_bdf is None:
        raise ValidationError("Intel Windows power requires the physical Intel PCI target.")
    return pci_bdf


def _frozen_power_members(
    record: GPURecoveryRecord, target: GPUPhysicalDevice, member: GPURecoveryMember
) -> tuple[GPURecoveryMember, ...]:
    require_record_target(record, target)
    members = tuple(item for item in record.members if item.backend == "intel_igcl")
    if member not in members or len(members) != len(POWER_ENDPOINTS):
        raise ValidationError("Intel power requires its complete native power footprint.")
    by_endpoint = {item.member_id: item for item in members}
    if set(by_endpoint) != {endpoint for endpoint, _ in POWER_ENDPOINTS}:
        raise ValidationError("Intel native power footprint has missing or duplicate endpoints.")
    return tuple(by_endpoint[endpoint] for endpoint, _ in POWER_ENDPOINTS)


def _power_goal(members: tuple[GPURecoveryMember, ...], goal: PowerGoal) -> tuple[PowerValue, ...]:
    values: list[PowerValue] = []
    for member, (endpoint, unit) in zip(members, POWER_ENDPOINTS, strict=True):
        value = member.original_value if goal == "original" else member.requested_value
        mode = member.original_mode if goal == "original" else member.requested_mode
        if (member.field, member.native_unit, member.domain_id, member.pstate_id) != (
            "power_limit",
            unit,
            None,
            None,
        ):
            raise ValidationError("Intel frozen power member conflicts with the native endpoint.")
        if (
            not is_strict_int(value)
            or not -(2**31) <= value < 2**31
            or member.original_mode != member.requested_mode
            or (endpoint != "sustained" and member.original_value != member.requested_value)
        ):
            raise ValidationError("Intel frozen power member contains an invalid configured value.")
        if endpoint in ("sustained", "burst"):
            if (
                not is_strict_int(mode)
                or mode not in (0, 1)
                or (endpoint == "sustained" and mode != 1)
            ):
                raise ValidationError("Intel frozen power mode is invalid.")
        elif mode is not None:
            raise ValidationError("Intel frozen power endpoint has no configured mode.")
        values.append((value, mode))
    return tuple(values)


def _power_observations(
    actual: tuple[PowerValue, ...], desired: tuple[PowerValue, ...]
) -> tuple[NativeMemberObservation, ...]:
    return tuple(
        NativeMemberObservation(value, mode, (value, mode) == expected)
        for (value, mode), expected in zip(actual, desired, strict=True)
    )


def read_igcl_power_footprint(
    record: GPURecoveryRecord,
    target: GPUPhysicalDevice,
    member: GPURecoveryMember,
    *,
    goal: PowerGoal,
) -> tuple[tuple[GPURecoveryMember, ...], tuple[NativeMemberObservation, ...]]:
    members = _frozen_power_members(record, target, member)
    desired = _power_goal(members, goal)
    with _observe_power_limits(_require_physical_target(target)) as (device, limits):
        _require_native_goal(device, desired[0][0])
        actual = _power_values(limits)
    return members, _power_observations(actual, desired)


def preflight_igcl_power(
    record: GPURecoveryRecord, prepared: GPUPreparedControl
) -> tuple[GPUControlPreflightRejection | None, tuple[Exception, ...]]:
    try:
        member = next((item for item in record.members if item.backend == "intel_igcl"), None)
        if member is None:
            raise ValidationError("Intel Windows power preflight requires its prepared member.")
        members = _frozen_power_members(record, prepared.target, member)
        original = _power_goal(members, "original")
        requested = _power_goal(members, "requested")
        with _observe_power_limits(_require_physical_target(prepared.target)) as (device, limits):
            _require_native_goal(device, requested[0][0])
            if _power_values(limits) not in (original, requested):
                raise StateError("Intel sustained power changed after preparation.")
    except HANDLED_RUNTIME_EXCEPTIONS as exception:
        return GPUControlPreflightRejection(
            "native_state_changed", "Intel Windows configured power is unavailable."
        ), (exception,)
    return None, ()


def invoke_igcl_prepared_member(
    record: GPURecoveryRecord,
    prepared: GPUPreparedControl,
    recovery: GPUControlRecoveryProtocol,
    token: CancellationTokenProtocol,
    member: GPURecoveryMember,
    *,
    goal: PowerGoal,
) -> GPUControlMemberInvocation:
    members = _frozen_power_members(record, prepared.target, member)
    desired = _power_goal(members, goal)
    original = _power_goal(members, "original")
    unattempted = tuple(GPUControlMemberResult(item, None, None, None) for item in members)
    if token.thread_event.is_set():
        return GPUControlMemberInvocation(prepared, unattempted, (), True)
    effect_invoked = False
    failures: list[Exception] = []
    results = unattempted
    try:
        pci_bdf = _require_physical_target(prepared.target)
        with _observe_power_limits(pci_bdf) as (device, limits):
            _require_native_goal(device, desired[0][0])
            before = _power_values(limits)
        if goal == "requested" and before not in (original, desired):
            raise StateError("Intel configured power changed outside the prepared request.")
        if before == desired:
            results = build_igcl_actuator_results(
                members, _power_observations(before, desired), None, invoked=False, goal=goal
            )
        elif not token.thread_event.is_set():
            for item in members:
                prepared = recovery.before_effect(prepared, recovery_member_key(item))
            try:
                with _observe_power_limits(pci_bdf) as (device, limits):
                    _require_native_goal(device, desired[0][0])
                    if _power_values(limits) != before:
                        raise StateError("Intel configured power changed before its native effect.")
                    if not token.thread_event.is_set():
                        effect_invoked = True
                        device.write_limits(limits, desired)
            except HANDLED_RUNTIME_EXCEPTIONS as exception:
                if not effect_invoked:
                    raise
                failures.append(exception)
            if effect_invoked:
                with _observe_power_limits(pci_bdf) as (_, limits):
                    actual = _power_values(limits)
                results = build_igcl_actuator_results(
                    members,
                    _power_observations(actual, desired),
                    "native_control_failed" if failures else None,
                    invoked=True,
                    goal=goal,
                )
    except HANDLED_RUNTIME_EXCEPTIONS as exception:
        if not effect_invoked:
            return build_native_query_failure_invocation(prepared, members, exception, goal)
        failures.append(exception)
        if results == unattempted:
            results = tuple(
                build_native_member_result(item, None, True, "native_query_failed", goal)
                for item in members
            )
    return GPUControlMemberInvocation(
        prepared, results, tuple(failures), token.thread_event.is_set()
    )
