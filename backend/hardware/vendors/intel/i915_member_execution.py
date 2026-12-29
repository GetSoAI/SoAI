"""SoAI - Durable i915 maximum invocation and original readback [backend/hardware/vendors/intel/i915_member_execution.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import replace
from typing import Literal

from core.concurrency.protocols import CancellationTokenProtocol
from core.errors.exceptions import StateError, ValidationError
from core.errors.unexpected_exceptions import HANDLED_RUNTIME_EXCEPTIONS
from core.filesystem.open_files import open_text
from core.hardware.gpu_control_operation_types import GPUControlPreflightRejection
from core.hardware.gpu_control_types import (
    GPUControlMemberInvocation,
    GPUControlMemberResult,
    GPUPreparedControl,
    NativeMemberObservation,
)
from core.hardware.gpu_recovery_records import GPURecoveryMember, GPURecoveryRecord
from core.hardware.protocols import GPUControlRecoveryProtocol
from core.validation.strict_integer import is_strict_int
from hardware.gpu_tuning.control_recovery_records import recovery_member_key
from hardware.gpu_tuning.native_control_results import (
    build_native_member_result,
    build_native_query_failure_invocation,
)
from hardware.vendors.intel.i915_controls import (
    I915Control,
    i915_control_members,
    read_i915_control,
)

__all__ = (
    "preflight_i915_control_record",
    "invoke_i915_prepared_member",
)


def preflight_i915_control_record(
    record: GPURecoveryRecord,
    prepared: GPUPreparedControl,
    *,
    goal: Literal["requested", "original"],
) -> tuple[GPUControlPreflightRejection | None, tuple[Exception, ...]]:
    try:
        members = tuple(member for member in record.members if member.backend == "intel_i915")
        footprints = {member.field: i915_control_members(record, member) for member in members}
        if not footprints or sum(map(len, footprints.values())) != len(members):
            raise ValidationError("i915 preflight requires its complete configured footprint.")
        for footprint in footprints.values():
            member = footprint[-1]
            control, _, observations = read_i915_control(record, prepared.target, member, goal=goal)
            _require_i915_goal(control, member, goal)
            if not observations[-1].target_matched and not control.writable:
                raise PermissionError("i915 configured limit is not writable.")
            _require_unchanged_request(control, member, observations, goal)
    except HANDLED_RUNTIME_EXCEPTIONS as exception:
        return GPUControlPreflightRejection(
            "native_state_changed", "i915 configured physical goal is unavailable."
        ), (exception,)
    return None, ()


def _require_i915_goal(
    control: I915Control,
    member: GPURecoveryMember,
    goal: Literal["requested", "original"],
) -> int:
    desired = member.original_value if goal == "original" else member.requested_value
    if (
        not is_strict_int(desired)
        or desired < control.minimum
        or (control.maximum is not None and desired > control.maximum)
    ):
        raise ValidationError("i915 configured goal conflicts with its actual native bounds.")
    return desired


def _require_unchanged_request(
    control: I915Control,
    member: GPURecoveryMember,
    observations: tuple[NativeMemberObservation, ...],
    goal: Literal["requested", "original"],
) -> None:
    if goal == "requested" and (
        any(not preserved.target_matched for preserved in observations[:-1])
        or control.configured[-1] not in (member.original_value, member.requested_value)
    ):
        raise StateError("i915 configured limit changed before its prepared request.")


def invoke_i915_prepared_member(
    record: GPURecoveryRecord,
    prepared: GPUPreparedControl,
    recovery: GPUControlRecoveryProtocol,
    token: CancellationTokenProtocol,
    member: GPURecoveryMember,
    *,
    goal: Literal["requested", "original"],
) -> GPUControlMemberInvocation:
    footprint = i915_control_members(record, member)
    actuated = footprint[-1]
    unattempted = GPUControlMemberInvocation(
        prepared,
        tuple(GPUControlMemberResult(item, None, None, None) for item in footprint),
        (),
        True,
    )
    if token.thread_event.is_set():
        return unattempted
    try:
        before, _, observations = read_i915_control(record, prepared.target, member, goal=goal)
        desired = _require_i915_goal(before, actuated, goal)
        _require_unchanged_request(before, actuated, observations, goal)
        if observations[-1].target_matched:
            outcomes = tuple(
                build_native_member_result(
                    item,
                    observed,
                    False,
                    None if observed.target_matched else "native_readback_mismatch",
                    goal,
                )
                for item, observed in zip(footprint, observations, strict=True)
            )
            return GPUControlMemberInvocation(prepared, outcomes, (), False)
        if not before.writable:
            raise PermissionError("i915 configured limit is not writable.")
    except HANDLED_RUNTIME_EXCEPTIONS as exception:
        return build_native_query_failure_invocation(prepared, footprint, exception, goal)
    if token.thread_event.is_set():
        return unattempted
    for item in footprint:
        prepared = recovery.before_effect(prepared, recovery_member_key(item))
    try:
        control, _, _ = read_i915_control(record, prepared.target, member, goal=goal)
        _require_i915_goal(control, actuated, goal)
        if not control.writable:
            raise PermissionError("i915 configured limit became unwritable before effect.")
        if control != before:
            raise StateError("i915 physical mapping or configured bounds changed before effect.")
    except HANDLED_RUNTIME_EXCEPTIONS as exception:
        return GPUControlMemberInvocation(
            prepared,
            tuple(
                build_native_member_result(item, None, False, "native_state_changed", goal)
                for item in footprint
            ),
            (exception,),
            False,
        )
    if token.thread_event.is_set():
        return replace(unattempted, prepared=prepared)
    failures: list[Exception] = []
    failure: str | None = None
    try:
        with open_text(control.path, mode="w", encoding="utf-8") as handle:
            text = f"{desired}\n"
            if handle.write(text) != len(text):
                raise StateError("i915 limit write did not consume its complete requested value.")
            handle.flush()
    except HANDLED_RUNTIME_EXCEPTIONS as exception:
        failures.append(exception)
        failure = "native_control_failed"
    readback: tuple[NativeMemberObservation, ...] = ()
    try:
        _, _, readback = read_i915_control(record, prepared.target, member, goal=goal)
    except HANDLED_RUNTIME_EXCEPTIONS as exception:
        failures.append(exception)
        failure = "native_query_failed"
    completed: list[GPUControlMemberResult] = []
    for index, endpoint in enumerate(footprint):
        observed_endpoint = readback[index] if readback else None
        endpoint_failure = failure
        if endpoint_failure is None and observed_endpoint is not None:
            if not observed_endpoint.target_matched:
                endpoint_failure = "native_readback_mismatch"
        completed.append(
            build_native_member_result(endpoint, observed_endpoint, True, endpoint_failure, goal)
        )
    outcomes = tuple(completed)
    if goal == "requested" and failure is None and readback and readback[0].target_matched:
        outcomes = (
            *(
                replace(item, recovery_member=replace(item.recovery_member, changed=False))
                for item in outcomes[:-1]
            ),
            outcomes[-1],
        )
    return GPUControlMemberInvocation(
        prepared, outcomes, tuple(failures), token.thread_event.is_set()
    )
