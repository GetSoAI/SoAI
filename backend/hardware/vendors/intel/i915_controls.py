"""SoAI - Intel i915 clock and power control readback [backend/hardware/vendors/intel/i915_controls.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Literal

from core.errors.exceptions import ValidationError
from core.hardware.gpu_control_types import NativeMemberObservation
from core.hardware.gpu_physical_identity import GPUPhysicalDevice
from core.hardware.gpu_recovery_records import GPURecoveryMember, GPURecoveryRecord
from core.validation.strict_integer import is_strict_int
from hardware.gpu_tuning.control_recovery_records import require_record_target
from hardware.vendors.intel.i915_frequency import read_i915_frequency_pair
from hardware.vendors.intel.i915_power import acquire_i915_power_state

__all__ = (
    "I915Control",
    "i915_control_members",
    "read_i915_control",
)


@dataclass(frozen=True, slots=True)
class I915Control:
    path: str
    mapping: tuple[str, ...]
    configured: tuple[int, ...]
    minimum: int
    maximum: int | None
    writable: bool


def i915_control_members(
    record: GPURecoveryRecord, member: GPURecoveryMember
) -> tuple[GPURecoveryMember, ...]:
    endpoints = (
        ("power:limit",) if member.field == "power_limit" else ("frequency:min", "frequency:max")
    )
    members = tuple(
        item
        for endpoint in endpoints
        for item in record.members
        if item.backend == "intel_i915" and item.member_id == endpoint
    )
    if len(members) != len(endpoints) or member not in members:
        raise ValidationError("i915 control requires its complete physical member footprint.")
    return members


def read_i915_control(
    record: GPURecoveryRecord,
    target: GPUPhysicalDevice,
    member: GPURecoveryMember,
    *,
    goal: Literal["requested", "original"],
) -> tuple[I915Control, tuple[GPURecoveryMember, ...], tuple[NativeMemberObservation, ...]]:
    if member.field == "power_limit":
        return _read_power(record, target, member, goal)
    state, members, observations = read_i915_frequency_pair(record, target, member, goal=goal)
    control = I915Control(
        os.path.join(state.gt_directory, "rps_max_freq_mhz"),
        (state.card_directory, state.device_directory, state.gt_directory),
        (state.minimum_mhz, state.maximum_mhz),
        state.minimum_mhz,
        state.upper_bound_mhz,
        state.writable,
    )
    return control, members, observations


def _read_power(
    record: GPURecoveryRecord,
    target: GPUPhysicalDevice,
    member: GPURecoveryMember,
    goal: Literal["requested", "original"],
) -> tuple[I915Control, tuple[GPURecoveryMember, ...], tuple[NativeMemberObservation, ...]]:
    require_record_target(record, target)
    pci_bdf = target.identity.pci_bdf_full
    members = i915_control_members(record, member)
    desired = member.original_value if goal == "original" else member.requested_value
    if (
        target.vendor != "intel"
        or pci_bdf is None
        or (
            member.native_unit,
            member.domain_id,
            member.pstate_id,
            member.original_mode,
            member.requested_mode,
        )
        != ("uW", None, None, None, None)
        or not is_strict_int(desired)
        or desired <= 0
    ):
        raise ValidationError("i915 power readback requires its exact physical limit member.")
    state = acquire_i915_power_state(pci_bdf)
    control = I915Control(
        os.path.join(state.sensor_directory, "power1_max"),
        (state.card_directory, state.sensor_directory),
        (state.limit_microwatts,),
        1,
        None,
        state.writable,
    )
    observation = NativeMemberObservation(
        state.limit_microwatts, None, state.limit_microwatts == desired
    )
    return control, members, (observation,)
