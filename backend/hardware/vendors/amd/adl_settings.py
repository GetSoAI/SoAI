"""SoAI - ADL frozen control records and verified native invocation [backend/hardware/vendors/amd/adl_settings.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import copy
from dataclasses import replace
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
from core.hardware.gpu_recovery_records import (
    GPURecoveryMember,
    GPURecoveryPhase,
    GPURecoveryRecord,
)
from core.validation.strict_integer import is_strict_int
from hardware.gpu_tuning.control_recovery_records import recovery_member_key, require_record_target
from hardware.gpu_tuning.native_control_results import (
    build_native_member_result,
    build_native_query_failure_invocation,
)
from hardware.vendors.amd.adl_capabilities import bind_adl_controls
from hardware.vendors.amd.adl_control_members import (
    observe_adl_control_member,
    prepare_adl_control_members,
)
from hardware.vendors.amd.adl_field_controls import write_adl_field
from hardware.vendors.amd.adl_observations import AdlControlObservation

if TYPE_CHECKING:
    from core.concurrency.protocols import CancellationTokenProtocol
    from core.hardware.protocols import GPUControlRecoveryProtocol
    from core.types.json import JSONDict
    from hardware.vendors.amd.adl_session import AdlSession

__all__ = (
    "prepare_adl_control_record",
    "preflight_adl_control_record",
    "invoke_adl_prepared_member",
)


def prepare_adl_control_record(
    session: AdlSession,
    *,
    target: GPUPhysicalDevice,
    operation_id: str,
    requested_settings: JSONDict,
    requested_modes: JSONDict,
) -> GPURecoveryRecord:
    observation = bind_adl_controls(session, target)
    members, units = prepare_adl_control_members(
        observation, requested_settings=requested_settings, requested_modes=requested_modes
    )
    return GPURecoveryRecord(
        operation_id=operation_id,
        device_id=target.device_id,
        physical_identity=target.identity,
        backend="amd_adl",
        phase=GPURecoveryPhase.PREPARED,
        requested_settings=copy.deepcopy(requested_settings),
        requested_modes=copy.deepcopy(requested_modes),
        requested_units=units,
        members=members,
        pci_bdf_observations=target.pci_bdf_observations,
        commit_intent=None,
    )


def preflight_adl_control_record(
    session: AdlSession,
    record: GPURecoveryRecord,
    prepared: GPUPreparedControl,
) -> tuple[GPUControlPreflightRejection | None, tuple[Exception, ...]]:
    try:
        require_record_target(record, prepared.target)
        observation = bind_adl_controls(session, prepared.target)
        if any(
            not observe_adl_control_member(
                observation,
                member,
                goal="requested",
                automatic=record.requested_modes[member.field] == "auto",
            )[1]
            for member in record.members
            if member.backend == "amd_adl"
        ):
            return (
                GPUControlPreflightRejection(
                    "native_state_changed", "ADL frozen native original or range changed."
                ),
                (),
            )
    except HANDLED_RUNTIME_EXCEPTIONS as exception:
        return GPUControlPreflightRejection(
            "native_query_failed", "ADL native preflight failed."
        ), (exception,)
    return None, ()


def invoke_adl_prepared_member(
    session: AdlSession,
    record: GPURecoveryRecord,
    prepared: GPUPreparedControl,
    recovery: GPUControlRecoveryProtocol,
    token: CancellationTokenProtocol,
    member: GPURecoveryMember,
    *,
    goal: Literal["requested", "original"],
) -> GPUControlMemberInvocation:
    require_record_target(record, prepared.target)
    if member not in record.members:
        raise ValidationError("ADL invocation requires its exact frozen native member.")
    footprint = tuple(
        item
        for item in record.members
        if item.backend == member.backend and item.field == member.field
    )
    automatic = goal == "requested" and record.requested_modes[member.field] == "auto"
    observation: AdlControlObservation | None = None
    for checkpointed in (False, True):
        if token.thread_event.is_set():
            return _cancelled(prepared, footprint)
        if checkpointed:
            for affected in footprint:
                prepared = recovery.before_effect(prepared, recovery_member_key(affected))
        try:
            observation = bind_adl_controls(session, prepared.target)
            observed = tuple(
                observe_adl_control_member(observation, affected, goal=goal, automatic=automatic)
                for affected in footprint
            )
        except HANDLED_RUNTIME_EXCEPTIONS as exception:
            return build_native_query_failure_invocation(prepared, footprint, exception, goal)
        safe = all(member_safe for _, member_safe in observed)
        if not safe or all(state.target_matched for state, _ in observed):
            return GPUControlMemberInvocation(
                prepared,
                tuple(
                    build_native_member_result(
                        affected, state, False, None if safe else "native_state_changed", goal
                    )
                    for affected, (state, _) in zip(footprint, observed, strict=True)
                ),
                (),
                False,
            )
    if token.thread_event.is_set():
        return _cancelled(prepared, footprint)
    if observation is None:
        raise ValidationError("ADL invocation lost its physical observation.")
    failures: list[Exception] = []
    failure = None
    try:
        _write_members(session, observation, footprint, goal=goal)
    except HANDLED_RUNTIME_EXCEPTIONS as exception:
        failures.append(exception)
        failure = "native_control_failed"
    try:
        configured = bind_adl_controls(session, prepared.target)
        outcomes = tuple(
            _written_member_result(
                affected,
                observe_adl_control_member(configured, affected, goal=goal)[0],
                failure,
                goal,
            )
            for affected in footprint
        )
    except HANDLED_RUNTIME_EXCEPTIONS as exception:
        failures.append(exception)
        outcomes = tuple(
            build_native_member_result(affected, None, True, "native_query_failed", goal)
            for affected in footprint
        )
    return GPUControlMemberInvocation(prepared, outcomes, tuple(failures), False)


def _cancelled(
    prepared: GPUPreparedControl, footprint: tuple[GPURecoveryMember, ...]
) -> GPUControlMemberInvocation:
    return GPUControlMemberInvocation(
        prepared,
        tuple(GPUControlMemberResult(affected, None, None, None) for affected in footprint),
        (),
        True,
    )


def _write_members(
    session: AdlSession,
    observation: AdlControlObservation,
    footprint: tuple[GPURecoveryMember, ...],
    *,
    goal: Literal["requested", "original"],
) -> None:
    targets: list[int | None] = []
    for member in footprint:
        value = member.original_value if goal == "original" else member.requested_value
        if value is not None and not is_strict_int(value):
            raise ValidationError("ADL frozen actuator requires a native integer target.")
        targets.append(value)
    statuses = write_adl_field(session, observation, footprint[0].field, tuple(targets))
    if any(not is_strict_int(status) for status in statuses):
        raise ValidationError("ADL native actuator status violates its integer ABI.")
    if any(statuses):
        raise StateError(
            "ADL native actuator failed after invocation.",
            details={
                "native_status": next(status for status in statuses if status),
                "actuator_invoked": True,
            },
        )


def _written_member_result(
    member: GPURecoveryMember,
    observed: NativeMemberObservation,
    failure: str | None,
    goal: Literal["requested", "original"],
) -> GPUControlMemberResult:
    if failure is None and not observed.target_matched:
        failure = "native_readback_mismatch"
    result = build_native_member_result(member, observed, True, failure, goal)
    current = (observed.value, observed.mode)
    preserved = (
        failure is None
        and member.changed is False
        and current
        == (member.original_value, member.original_mode)
        == (member.requested_value, member.requested_mode)
    )
    if not preserved:
        return result
    return replace(result, recovery_member=replace(result.recovery_member, changed=False))
