"""SoAI - AMD fan counter targets and exact original reconciliation [backend/hardware/vendors/amd/fan_control_targets.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
from typing import TYPE_CHECKING, Literal

from core.errors.exceptions import StateError, ValidationError
from core.hardware.gpu_control_types import NativeMemberObservation
from core.hardware.gpu_physical_identity import GPUPhysicalBindingState
from core.validation.strict_integer import is_strict_int
from core.validation.strict_numbers import require_int_in_range_strict
from hardware.gpu_inventory.physical_binding import resolve_gpu_physical_binding
from hardware.gpu_tuning.control_recovery_records import create_observed_recovery_member
from hardware.vendors.amd.fan_controller_observations import (
    AmdFanControllerInformation,
    read_amdgpu_fan_controller,
)
from hardware.vendors.amd.native_control_observations import acquire_amd_control_state

if TYPE_CHECKING:
    from core.hardware.gpu_physical_identity import GPUPhysicalDevice
    from core.hardware.gpu_recovery_records import GPURecoveryMember, GPURecoveryRecord
    from core.system.protocols import CommandExecutorProtocol
    from core.types.json import JSONDict, JSONValue
    from hardware.vendors.amd.native_control_observations import AmdFanDomain

__all__ = (
    "AMD_FAN_COUNTER_UNIT",
    "fan_controller_percentages",
    "fan_counter_percentage",
    "prepare_amdgpu_fan_member",
    "query_amdgpu_fan_capabilities",
    "read_amdgpu_fan_member",
)

AMD_FAN_COUNTER_UNIT = "fan_ticks"


def query_amdgpu_fan_capabilities(
    executor: CommandExecutorProtocol, selected: JSONDict
) -> JSONDict | None:
    binding = resolve_gpu_physical_binding(selected, [selected])
    target = binding.device
    if binding.state != GPUPhysicalBindingState.BOUND or target is None or target.vendor != "amd":
        return None
    state = acquire_amd_control_state(
        executor, target=target, fields=("fan_speed",), control_backend="amd_overdrive"
    )
    if len(state.fans) != 1:
        return None
    fan = state.fans[0]
    controller = read_amdgpu_fan_controller(executor, target=state.device, fan=fan)
    _commands(fan, controller, controller.mode, controller.configured_counter)
    percentages = fan_controller_percentages(controller, fan)
    if not percentages:
        raise StateError("AMD fan controller has no representable public percentage.")
    current: int | None = None
    if controller.mode == 1 and controller.configured_counter is not None:
        percentage = fan_counter_percentage(controller.configured_counter, controller.duty_scale)
        if (
            percentage in percentages
            and _percentage_counter(percentage, controller.duty_scale)
            == controller.configured_counter
        ):
            current = percentage
    result: JSONDict = {
        "min": percentages[0],
        "max": percentages[-1],
        "current": current,
        "default": None,
        "mode": "auto" if controller.mode == 2 else "manual",
        "supported": True,
        "numeric_supported": True,
        "auto_supported": True,
        "requires_admin": True,
        "control_backend": "amd_overdrive",
        "unsupported_reason": None,
        "error": None,
        "unit": "%",
        "auto_requires_apply": False,
    }
    if len(percentages) != percentages[-1] - percentages[0] + 1:
        result["allowed_values"] = list(percentages)
    return result


def fan_counter_percentage(counter: int, duty_scale: int) -> int:
    return (counter * 100 + duty_scale // 2) // duty_scale


def _percentage_counter(percentage: int, duty_scale: int) -> int:
    return (percentage * duty_scale + 50) // 100


def fan_controller_percentages(
    controller: AmdFanControllerInformation, fan: AmdFanDomain
) -> list[int]:
    return [
        percentage
        for percentage in range(101)
        if fan_counter_percentage(
            _percentage_counter(percentage, controller.duty_scale), controller.duty_scale
        )
        == percentage
        and fan.minimum
        <= (
            _percentage_counter(percentage, controller.duty_scale) * 255 + controller.duty_scale - 1
        )
        // controller.duty_scale
        <= fan.maximum
    ]


def _member_id(fan: AmdFanDomain, controller: AmdFanControllerInformation) -> str:
    return (
        f"fan_counter:{fan.native_id}:{controller.layout}:"
        f"{controller.duty_scale}:{controller.reference_frequency_khz}"
    )


def _commands(
    fan: AmdFanDomain, controller: AmdFanControllerInformation, mode: int, counter: JSONValue
) -> tuple[tuple[str, str], ...]:
    if mode in (0, 2):
        if counter is not None:
            raise ValidationError("AMD automatic fan policy must not freeze a measured target.")
        if fan.curve is not None:
            return ((fan.path, "r"), (fan.path, "c"))
        return ((fan.policy_path, str(mode)),)
    if not is_strict_int(counter):
        raise ValidationError("AMD configured fan target must be an actual native integer.")
    if mode == 1:
        if not 0 <= counter <= controller.duty_scale:
            raise ValidationError("AMD configured PWM target is outside its native counter range.")
        pwm = (counter * 255 + controller.duty_scale - 1) // controller.duty_scale
        if not fan.minimum <= pwm <= fan.maximum:
            raise StateError("AMD configured PWM target cannot be restored through its interface.")
        if fan.curve is not None:
            points = fan.curve.constant_speed_commands(counter)
            return tuple((fan.path, payload) for payload in (*points, "c"))
        return ((fan.policy_path, "1"), (fan.path, str(pwm)))
    if mode != 5 or counter <= 0 or controller.rpm_range is None:
        raise StateError("AMD configured RPM target lacks its native conversion authority.")
    numerator = 60 * controller.reference_frequency_khz * 1000 // 8
    rpm = numerator // counter
    minimum, maximum = controller.rpm_range
    if not max(1, minimum) <= rpm <= maximum or numerator // rpm != counter:
        raise StateError("AMD configured RPM target cannot be restored through its interface.")
    return (
        (fan.policy_path, "1"),
        (os.path.join(os.path.dirname(fan.path), "fan1_target"), str(rpm)),
    )


def prepare_amdgpu_fan_member(
    executor: CommandExecutorProtocol,
    *,
    target: GPUPhysicalDevice,
    fan: AmdFanDomain,
    value: JSONValue,
    mode: JSONValue,
) -> GPURecoveryMember:
    controller = read_amdgpu_fan_controller(executor, target=target, fan=fan)
    _commands(fan, controller, controller.mode, controller.configured_counter)
    requested_counter: int | None
    if mode == "auto":
        requested_mode, requested_counter = 2, None
    elif mode == "manual":
        percentage = require_int_in_range_strict(
            value, minimum=0, maximum=100, error_message="AMD fan percent is invalid."
        )
        if percentage not in fan_controller_percentages(controller, fan):
            raise ValidationError("AMD fan percent is not representable by its native controller.")
        requested_mode = 1
        requested_counter = _percentage_counter(percentage, controller.duty_scale)
    else:
        raise ValidationError("AMD fan policy conflicts with its requested value.")
    _commands(fan, controller, requested_mode, requested_counter)
    return create_observed_recovery_member(
        field="fan_speed",
        member_id=_member_id(fan, controller),
        original_value=controller.configured_counter,
        original_mode=controller.mode,
        requested_value=requested_counter,
        requested_mode=requested_mode,
        backend="amd_overdrive",
        native_unit=AMD_FAN_COUNTER_UNIT,
        domain_id=None,
        pstate_id=None,
    )


def read_amdgpu_fan_member(
    executor: CommandExecutorProtocol,
    *,
    target: GPUPhysicalDevice,
    fan: AmdFanDomain,
    record: GPURecoveryRecord,
    member: GPURecoveryMember,
    goal: Literal["requested", "original"],
) -> tuple[NativeMemberObservation, bool, tuple[tuple[str, str], ...]]:
    controller = read_amdgpu_fan_controller(executor, target=target, fan=fan)
    if (
        (member.field, member.native_unit, member.domain_id, member.pstate_id, member.backend)
        != ("fan_speed", AMD_FAN_COUNTER_UNIT, None, None, "amd_overdrive")
        or member.member_id != _member_id(fan, controller)
        or not is_strict_int(member.original_mode)
    ):
        raise StateError("AMD frozen fan controller or conversion authority changed.")
    original_commands = _commands(fan, controller, member.original_mode, member.original_value)
    original_matches = (controller.configured_counter, controller.mode) == (
        member.original_value,
        member.original_mode,
    )
    if goal == "original":
        return (
            NativeMemberObservation(
                controller.configured_counter, controller.mode, original_matches
            ),
            True,
            original_commands,
        )
    if goal != "requested" or not is_strict_int(member.requested_mode):
        raise ValidationError("AMD fan observation requires its explicit native goal and policy.")
    if record.requested_units.get("fan_speed") != "%":
        raise ValidationError("AMD frozen fan user units are invalid.")
    if record.requested_modes.get("fan_speed") == "auto":
        meaning = member.requested_mode == 2 and member.requested_value is None
    else:
        percentage = require_int_in_range_strict(
            record.requested_settings.get("fan_speed"),
            minimum=0,
            maximum=100,
            error_message="AMD frozen fan percent is invalid.",
        )
        meaning = (
            record.requested_modes.get("fan_speed") == "manual"
            and member.requested_mode == 1
            and percentage in fan_controller_percentages(controller, fan)
            and member.requested_value == _percentage_counter(percentage, controller.duty_scale)
        )
    mode, value = member.requested_mode, member.requested_value
    commands = _commands(fan, controller, mode, value)
    matched = (controller.configured_counter, controller.mode) == (value, mode)
    return (
        NativeMemberObservation(
            controller.configured_counter,
            controller.mode,
            matched and meaning,
        ),
        original_matches and meaning,
        commands,
    )
