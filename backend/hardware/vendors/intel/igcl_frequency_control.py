"""SoAI - Durable Intel Windows physical core frequency actuation [backend/hardware/vendors/intel/igcl_frequency_control.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Literal

from core.errors.exceptions import StateError, ValidationError
from core.errors.unexpected_exceptions import HANDLED_RUNTIME_EXCEPTIONS
from core.hardware.gpu_control_operation_types import (
    GPUControlPreflightRejection,
    GPUControlUnsupportedError,
)
from core.hardware.gpu_control_types import (
    GPUControlMemberInvocation,
    GPUControlMemberResult,
    NativeMemberObservation,
)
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
from hardware.vendors.intel.igcl_frequency import open_igcl_core_frequency

if TYPE_CHECKING:
    from core.concurrency.protocols import CancellationTokenProtocol
    from core.hardware.gpu_control_types import GPUPreparedControl
    from core.hardware.gpu_physical_identity import GPUPhysicalDevice
    from core.hardware.gpu_recovery_records import GPURecoveryMember, GPURecoveryRecord
    from core.hardware.protocols import GPUControlRecoveryProtocol
    from core.types.json import JSONDict
    from hardware.vendors.intel.igcl_frequency import IgclCoreFrequency

    type FrequencyGoal = Literal["requested", "original"]

__all__ = (
    "invoke_igcl_frequency_member",
    "preflight_igcl_frequency",
    "prepare_igcl_frequency",
    "read_igcl_frequency_capability",
    "read_igcl_frequency_footprint",
)

BACKEND = "intel_igcl_frequency"
FREQUENCY_ENDPOINTS = ("frequency:min", "frequency:max", "frequency:offset")


def _read_controllable_configuration(
    core: IgclCoreFrequency, *, with_overclock: bool
) -> tuple[float, ...]:
    if not core.writable:
        raise GPUControlUnsupportedError(
            "Intel driver does not authorize control of the physical core domain."
        )
    return core.read_configuration(with_overclock=with_overclock)


def read_igcl_frequency_capability(pci_bdf: str) -> JSONDict:
    with open_igcl_core_frequency(pci_bdf) as core:
        overclock = core.overclock()
        values = _read_controllable_configuration(core, with_overclock=overclock is not None)
        minimum, maximum = values[:2]
        current = (
            maximum
            if len(values) == 2 or values[2] == 0
            else (
                overclock.reference + values[2]
                if overclock is not None and maximum == core.maximum_mhz
                else None
            )
        )
        permitted = core.available_targets(minimum)
        if len(permitted) < 2:
            raise StateError("Intel driver provides no distinct integral core clock choices.")
    return {
        "min": permitted[0],
        "max": permitted[-1],
        "current": current,
        "allowed_values": list(permitted),
        "supported": True,
        "requires_admin": True,
        "control_backend": BACKEND,
        "numeric_supported": True,
        "auto_supported": False,
        "auto_requires_apply": True,
    }


def _require_intel_pci(target: GPUPhysicalDevice) -> str:
    pci_bdf = target.identity.pci_bdf_full
    if target.vendor != "intel" or pci_bdf is None:
        raise ValidationError("Intel Windows frequency requires its physical Intel PCI target.")
    return pci_bdf


def prepare_igcl_frequency(
    *,
    target: GPUPhysicalDevice,
    operation_id: str,
    requested_settings: JSONDict,
    requested_modes: JSONDict,
) -> GPURecoveryRecord:
    if set(requested_settings) != {"core_clock"} or requested_modes != {"core_clock": "manual"}:
        raise ValidationError("Intel Windows supports physically scoped manual maximum frequency.")
    requested = require_positive_int_strict(
        requested_settings["core_clock"], error_message="Intel core clock must be an integral MHz."
    )
    with open_igcl_core_frequency(_require_intel_pci(target)) as core:
        original = _read_controllable_configuration(
            core, with_overclock=core.overclock() is not None
        )
        desired = core.target_configuration(requested, original[0])
    return create_prepared_recovery_record(
        operation_id=operation_id,
        target=target,
        backend=BACKEND,
        requested_settings=requested_settings,
        requested_modes=requested_modes,
        requested_units={"core_clock": "MHz"},
        members=tuple(
            create_observed_recovery_member(
                field="core_clock",
                member_id=endpoint,
                backend=BACKEND,
                native_unit="MHz",
                domain_id=None,
                pstate_id=None,
                original_value=before,
                original_mode=None,
                requested_value=after,
                requested_mode=None,
            )
            for endpoint, before, after in zip(
                FREQUENCY_ENDPOINTS[: len(original)], original, desired, strict=True
            )
        ),
    )


def _frequency_members(
    record: GPURecoveryRecord, target: GPUPhysicalDevice, selected: GPURecoveryMember
) -> tuple[GPURecoveryMember, ...]:
    require_record_target(record, target)
    members = tuple(item for item in record.members if item.backend == BACKEND)
    endpoints = {item.member_id: item for item in members}
    if (
        len(members) not in (2, 3)
        or selected not in members
        or len(endpoints) != len(members)
        or set(endpoints) != set(FREQUENCY_ENDPOINTS[: len(members)])
    ):
        raise ValidationError("Intel core recovery requires its complete configured footprint.")
    ordered = tuple(endpoints[endpoint] for endpoint in FREQUENCY_ENDPOINTS[: len(members)])
    if ordered[0].original_value != ordered[0].requested_value:
        raise ValidationError("Intel core maximum control must preserve its configured minimum.")
    return ordered


def _frequency_goal(
    members: tuple[GPURecoveryMember, ...], goal: FrequencyGoal
) -> tuple[float, ...]:
    values: list[float] = []
    for member in members:
        value = member.original_value if goal == "original" else member.requested_value
        if (
            (member.field, member.native_unit) != ("core_clock", "MHz")
            or any(
                item is not None
                for item in (
                    member.domain_id,
                    member.pstate_id,
                    member.original_mode,
                    member.requested_mode,
                )
            )
            or not isinstance(value, int | float)
            or isinstance(value, bool)
            or not math.isfinite(value)
        ):
            raise ValidationError("Intel core recovery has an invalid configured endpoint.")
        values.append(float(value))
    return tuple(values)


def _frequency_observations(
    actual: tuple[float, ...], desired: tuple[float, ...]
) -> tuple[NativeMemberObservation, ...]:
    return tuple(
        NativeMemberObservation(value, None, value == expected)
        for value, expected in zip(actual, desired, strict=True)
    )


def read_igcl_frequency_footprint(
    record: GPURecoveryRecord,
    target: GPUPhysicalDevice,
    member: GPURecoveryMember,
    *,
    goal: FrequencyGoal,
) -> tuple[tuple[GPURecoveryMember, ...], tuple[NativeMemberObservation, ...]]:
    members = _frequency_members(record, target, member)
    desired = _frequency_goal(members, goal)
    with open_igcl_core_frequency(_require_intel_pci(target)) as core:
        core.require_configuration(desired)
        actual = core.read_configuration(with_overclock=len(desired) == 3)
    return members, _frequency_observations(actual, desired)


def preflight_igcl_frequency(
    record: GPURecoveryRecord, prepared: GPUPreparedControl
) -> tuple[GPUControlPreflightRejection | None, tuple[Exception, ...]]:
    try:
        selected = next((item for item in record.members if item.backend == BACKEND), None)
        if selected is None:
            raise ValidationError("Intel core preflight requires its prepared member.")
        members = _frequency_members(record, prepared.target, selected)
        original, desired = _frequency_goal(members, "original"), _frequency_goal(
            members, "requested"
        )
        with open_igcl_core_frequency(_require_intel_pci(prepared.target)) as core:
            core.require_configuration(desired)
            if _read_controllable_configuration(core, with_overclock=len(desired) == 3) not in (
                original,
                desired,
            ):
                raise StateError("Intel core range changed after preparation.")
    except HANDLED_RUNTIME_EXCEPTIONS as exception:
        return GPUControlPreflightRejection(
            "native_state_changed", "Intel Windows configured core frequency is unavailable."
        ), (exception,)
    return None, ()


def invoke_igcl_frequency_member(
    record: GPURecoveryRecord,
    prepared: GPUPreparedControl,
    recovery: GPUControlRecoveryProtocol,
    token: CancellationTokenProtocol,
    member: GPURecoveryMember,
    *,
    goal: FrequencyGoal,
) -> GPUControlMemberInvocation:
    members = _frequency_members(record, prepared.target, member)
    desired = _frequency_goal(members, goal)
    original = _frequency_goal(members, "original")
    unattempted = tuple(GPUControlMemberResult(item, None, None, None) for item in members)
    if token.thread_event.is_set():
        return GPUControlMemberInvocation(prepared, unattempted, (), True)
    invoked = False
    failures: list[Exception] = []
    outcomes = unattempted
    try:
        pci_bdf = _require_intel_pci(prepared.target)
        with open_igcl_core_frequency(pci_bdf) as core:
            core.require_configuration(desired)
            before = _read_controllable_configuration(core, with_overclock=len(desired) == 3)
        if goal == "requested" and before not in (original, desired):
            raise StateError("Intel core range changed outside the prepared request.")
        if before == desired:
            outcomes = build_igcl_actuator_results(
                members, _frequency_observations(before, desired), None, invoked=False, goal=goal
            )
        elif not token.thread_event.is_set():
            for item in members:
                prepared = recovery.before_effect(prepared, recovery_member_key(item))
            try:
                with open_igcl_core_frequency(pci_bdf) as core:
                    core.require_configuration(desired)
                    if (
                        _read_controllable_configuration(core, with_overclock=len(desired) == 3)
                        != before
                    ):
                        raise StateError("Intel core range changed before its native effect.")
                    if not token.thread_event.is_set():
                        invoked = True
                        core.write_configuration(desired, before=before)
            except HANDLED_RUNTIME_EXCEPTIONS as exception:
                if not invoked:
                    raise
                failures.append(exception)
            if invoked:
                with open_igcl_core_frequency(pci_bdf) as core:
                    actual = core.read_configuration(with_overclock=len(desired) == 3)
                outcomes = build_igcl_actuator_results(
                    members,
                    _frequency_observations(actual, desired),
                    "native_control_failed" if failures else None,
                    invoked=True,
                    goal=goal,
                )
    except HANDLED_RUNTIME_EXCEPTIONS as exception:
        if not invoked:
            return build_native_query_failure_invocation(prepared, members, exception, goal)
        failures.append(exception)
        if outcomes == unattempted:
            outcomes = tuple(
                build_native_member_result(item, None, True, "native_query_failed", goal)
                for item in members
            )
    return GPUControlMemberInvocation(
        prepared, outcomes, tuple(failures), token.thread_event.is_set()
    )
