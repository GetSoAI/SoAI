"""SoAI - Intel Windows whole-actuator readback evidence [backend/hardware/vendors/intel/igcl_actuator_results.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, Literal

from hardware.gpu_tuning.native_control_results import build_native_member_result

if TYPE_CHECKING:
    from core.hardware.gpu_control_types import GPUControlMemberResult, NativeMemberObservation
    from core.hardware.gpu_recovery_records import GPURecoveryMember

__all__ = ("build_igcl_actuator_results",)


def build_igcl_actuator_results(
    members: tuple[GPURecoveryMember, ...],
    observations: tuple[NativeMemberObservation, ...],
    failure: str | None,
    *,
    invoked: bool,
    goal: Literal["requested", "original"],
) -> tuple[GPUControlMemberResult, ...]:
    results: list[GPUControlMemberResult] = []
    for member, observation in zip(members, observations, strict=True):
        endpoint_failure = failure
        if endpoint_failure is None and not observation.target_matched:
            endpoint_failure = "native_readback_mismatch"
        result = build_native_member_result(member, observation, invoked, endpoint_failure, goal)
        if (
            goal == "requested"
            and invoked
            and (observation.value, observation.mode)
            == (
                member.original_value,
                member.original_mode,
            )
        ):
            result = replace(result, recovery_member=replace(result.recovery_member, changed=False))
        results.append(result)
    return tuple(results)
