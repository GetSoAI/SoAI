"""SoAI - ADL native member planning and exact configured observations [backend/hardware/vendors/amd/adl_control_members.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

from core.errors.exceptions import ValidationError
from core.hardware.gpu_control_types import NativeMemberObservation
from core.hardware.gpu_recovery_records import (
    GPUEffectState,
    GPUOriginalObservationState,
    GPURecoveryMember,
    GPURestorationState,
    GPUVerificationState,
)
from core.validation.strict_integer import is_strict_int
from core.validation.strict_numbers import require_int_in_range_strict
from hardware.vendors.amd.adl_field_controls import (
    ADL_CONTROL_FIELDS,
    adl_field_targets,
    read_adl_field,
)

if TYPE_CHECKING:
    from core.types.json import JSONDict, JSONValue
    from hardware.vendors.amd.adl_observations import (
        AdlControlObservation,
        AdlFieldControl,
        AdlFieldMember,
    )

__all__ = (
    "observe_adl_control_member",
    "prepare_adl_control_members",
)


def prepare_adl_control_members(
    observation: AdlControlObservation,
    *,
    requested_settings: JSONDict,
    requested_modes: JSONDict,
) -> tuple[tuple[GPURecoveryMember, ...], JSONDict]:
    if (
        not requested_settings
        or not set(requested_settings).issubset(field for field, _ in ADL_CONTROL_FIELDS)
        or set(requested_settings) != set(requested_modes)
        or any(mode not in ("auto", "manual") for mode in requested_modes.values())
    ):
        raise ValidationError("ADL preparation requires complete selected fields and modes.")
    members: list[GPURecoveryMember] = []
    units: JSONDict = {}
    for field, requested in requested_settings.items():
        control = read_adl_field(observation, field)
        units[field] = control.unit
        target = _public_target(control, requested, automatic=requested_modes[field] == "auto")
        members.extend(
            GPURecoveryMember(
                field=field,
                member_id=member.member_id,
                domain_id=None,
                pstate_id=None,
                original_value=member.value,
                original_mode=member.mode,
                native_unit=member.unit,
                original_observation=GPUOriginalObservationState.OBSERVED,
                effect=GPUEffectState.NOT_ATTEMPTED,
                verification=GPUVerificationState.NOT_ATTEMPTED,
                restoration=GPURestorationState.NOT_REQUIRED,
                backend="amd_adl",
                changed=False,
                requested_value=value,
                requested_mode=mode,
            )
            for member, (value, mode) in zip(
                control.members,
                adl_field_targets(observation, control, field, target),
                strict=True,
            )
        )
    return tuple(members), units


def _public_target(
    control: AdlFieldControl, requested: JSONValue, *, automatic: bool
) -> int | None:
    if automatic:
        if requested != "auto" and (
            not is_strict_int(requested) or control.default is None or requested != control.default
        ):
            raise ValidationError("ADL automatic setting conflicts with its actual native default.")
        return None
    return require_int_in_range_strict(
        requested,
        minimum=control.minimum,
        maximum=control.maximum,
        error_message="ADL target is outside its actual native range.",
    )


def observe_adl_control_member(
    observation: AdlControlObservation,
    member: GPURecoveryMember,
    *,
    goal: Literal["requested", "original"],
    automatic: bool = False,
) -> tuple[NativeMemberObservation, bool]:
    if goal not in ("requested", "original"):
        raise ValidationError("ADL observation requires its explicit frozen native goal.")
    native = next(
        (
            candidate
            for candidate in read_adl_field(observation, member.field).members
            if candidate.member_id == member.member_id
        ),
        None,
    )
    original = (member.original_value, member.original_mode)
    requested = (member.requested_value, member.requested_mode)
    if native is None or (
        member.backend,
        member.native_unit,
        member.domain_id,
        member.pstate_id,
        member.original_observation,
    ) != ("amd_adl", native.unit, None, None, GPUOriginalObservationState.OBSERVED):
        raise ValidationError("ADL frozen member does not match its native control.")
    if not all(_target_shape_valid(native, *target) for target in (original, requested)):
        raise ValidationError("ADL frozen member does not match its native quantity.")
    current = (native.value, native.mode)
    target = original if goal == "original" else requested
    target_safe = _target_restorable(native, target[0])
    safe = target_safe and (
        goal == "original" or _target_restorable(native, original[0]) and current == original
    )
    if (
        automatic
        and goal == "requested"
        and native.default is not None
        and native.default not in (original[0], requested[0])
    ):
        safe = False
    return (
        NativeMemberObservation(native.value, native.mode, target_safe and current == target),
        safe,
    )


def _target_shape_valid(
    native: AdlFieldMember, value: int | float | None, mode: int | str | None
) -> bool:
    if native.mode is None:
        return mode is None and is_strict_int(value)
    return mode == 0 and value is None or mode == 1 and is_strict_int(value)


def _target_restorable(native: AdlFieldMember, value: int | float | None) -> bool:
    return value is None or native.minimum <= value <= native.maximum
