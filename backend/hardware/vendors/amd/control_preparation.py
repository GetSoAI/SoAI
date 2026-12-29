"""SoAI - Complete AMD native original and target planning [backend/hardware/vendors/amd/control_preparation.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import copy
from typing import NoReturn

from core.errors.exceptions import StateError, ValidationError
from core.hardware.gpu_control_operation_types import (
    GPUClockControlUnsupportedError,
    GPUControlUnsupportedError,
)
from core.hardware.gpu_physical_identity import GPUPhysicalDevice
from core.hardware.gpu_recovery_records import GPURecoveryMember, GPURecoveryRecord
from core.hardware.gpu_settings_contract import (
    GPU_CLOCK_SETTING_FIELDS,
    GPU_DIRECT_SETTING_FIELDS,
)
from core.system.protocols import CommandExecutorProtocol
from core.types.json import JSONDict, JSONValue
from core.validation.strict_integer import is_strict_int
from core.validation.strict_numbers import require_int_in_range_strict, require_positive_int_strict
from core.validation.strings import require_canonical_trimmed_json_text
from hardware.gpu_tuning.control_recovery_records import (
    create_observed_recovery_member,
    create_prepared_recovery_record,
)
from hardware.vendors.amd.fan_control_targets import prepare_amdgpu_fan_member
from hardware.vendors.amd.native_control_observations import (
    AmdNativeControlState,
    acquire_amd_control_state,
)
from hardware.vendors.amd.overdrive_observations import AmdOverdriveObservation

__all__ = ("prepare_amd_control_record",)


def prepare_amd_control_record(
    executor: CommandExecutorProtocol,
    *,
    target: GPUPhysicalDevice,
    operation_id: str,
    control_backend: str,
    requested_settings: JSONDict,
    requested_modes: JSONDict,
) -> GPURecoveryRecord:
    require_canonical_trimmed_json_text(operation_id, error_message="AMD operation ID is invalid.")
    settings, modes = copy.deepcopy(requested_settings), copy.deepcopy(requested_modes)
    if (
        control_backend not in ("amd_smi", "amd_overdrive")
        or not settings
        or not set(settings).issubset(GPU_DIRECT_SETTING_FIELDS)
        or set(settings) != set(modes)
    ):
        raise ValidationError("AMD preparation requires complete selected user fields and modes.")
    for field, value in settings.items():
        if modes[field] not in ("auto", "manual") or (value == "auto" and modes[field] != "auto"):
            raise ValidationError("AMD requested policy conflicts with its user value.")
        if value != "auto":
            if field == "fan_speed":
                require_int_in_range_strict(
                    value, minimum=0, maximum=100, error_message="AMD fan percent is invalid."
                )
            elif field == "power_limit" or not is_strict_int(value):
                require_positive_int_strict(value, error_message="AMD numeric target is invalid.")
    state = acquire_amd_control_state(
        executor, target=target, fields=tuple(settings), control_backend=control_backend
    )
    members: list[GPURecoveryMember] = []
    units: JSONDict = {}
    if "power_limit" in settings:
        if not state.power_domains:
            _raise_missing_monitor_facility(state, "power-cap")
        automatic: set[int] = set()
        for power in state.power_domains:
            native = (
                power.default
                if modes["power_limit"] == "auto"
                else require_positive_int_strict(
                    settings["power_limit"], error_message="AMD watts are invalid."
                )
                * 1000000
            )
            if native is None:
                raise StateError("AMD automatic power target is unavailable.")
            native = require_int_in_range_strict(
                native,
                minimum=power.minimum,
                maximum=power.maximum,
                error_message="AMD power target is outside actual constraints.",
            )
            if not power.minimum <= power.current <= power.maximum:
                raise ValidationError("AMD original power cap cannot be restored.")
            automatic.add(native)
            members.append(
                create_observed_recovery_member(
                    field="power_limit",
                    member_id=f"power:{power.native_id}",
                    original_value=power.current,
                    original_mode=None,
                    requested_value=native,
                    requested_mode=None,
                    backend=control_backend,
                    native_unit="uW",
                    domain_id=None,
                    pstate_id=None,
                )
            )
        if modes["power_limit"] == "auto":
            if len(automatic) != 1:
                raise StateError("AMD automatic power domains have no uniform user-watt target.")
            settings["power_limit"] = next(iter(automatic)) / 1000000
        units["power_limit"] = "W"
    if "fan_speed" in settings:
        if not state.fans:
            _raise_missing_monitor_facility(state, "fan-policy")
        if control_backend == "amd_overdrive":
            if len(state.fans) != 1:
                raise StateError(
                    "AMD configured fan controller requires complete single-fan coverage."
                )
            members.append(
                prepare_amdgpu_fan_member(
                    executor,
                    target=state.device,
                    fan=state.fans[0],
                    value=settings["fan_speed"],
                    mode=modes["fan_speed"],
                )
            )
        else:
            if modes["fan_speed"] != "auto":
                raise StateError("AMD selected fan percent readback conversion is unproved.")
            for fan in state.fans:
                if fan.policy == 1:
                    raise StateError("AMD manual fan original configured target is unproved.")
                members.append(
                    create_observed_recovery_member(
                        field="fan_speed",
                        member_id=f"fan:{fan.native_id}",
                        original_value=fan.observed_pwm,
                        original_mode=fan.policy,
                        requested_value=None,
                        requested_mode=2,
                        backend=control_backend,
                        native_unit="PWM255",
                        domain_id=None,
                        pstate_id=None,
                    )
                )
        if modes["fan_speed"] == "auto":
            settings["fan_speed"] = "auto"
        units["fan_speed"] = "%"
    if any(field in settings for field in GPU_CLOCK_SETTING_FIELDS):
        if control_backend != "amd_overdrive":
            raise StateError("AMD configured native clock-domain authority is unavailable.")
        if state.overdrive is None:
            raise GPUClockControlUnsupportedError("AMD driver publishes no overclocking table.")
        if state.overdrive.additional_rows:
            raise StateError("AMD native commit footprint includes unproved mutable domains.")
        targets = {
            field: _clock_target(state.overdrive, field, settings[field], modes[field])
            for field in GPU_CLOCK_SETTING_FIELDS
            if field in settings
        }
        offset = state.overdrive.core_offset
        core_members = (
            tuple((f"clock:{index}", value) for index, value in state.overdrive.sclk_levels)
            if offset is None
            else (("clock:offset", offset),)
        )
        memory_members = tuple(
            (f"clock:{index}", value) for index, value in state.overdrive.mclk_levels
        )
        for field, domain, clocks in (
            ("core_clock", 0, core_members),
            ("mem_clock", 1, memory_members),
        ):
            for member_id, original in clocks:
                adjustable = member_id == clocks[-1][0]
                members.append(
                    create_observed_recovery_member(
                        field=field,
                        member_id=member_id,
                        original_value=original,
                        original_mode=None,
                        requested_value=targets.get(field, original) if adjustable else original,
                        requested_mode=None,
                        backend=control_backend,
                        native_unit="MHz",
                        domain_id=domain,
                        pstate_id=None,
                    )
                )
            if clocks:
                if field not in settings:
                    settings[field], modes[field] = clocks[-1][1], "manual"
                units[field] = "MHz"
        if any(
            member.original_value != member.requested_value
            for member in members
            if member.field in GPU_CLOCK_SETTING_FIELDS
        ):
            if state.performance_mode is None:
                raise StateError("AMD clock commit requires its actual performance original.")
            members.insert(
                0,
                create_observed_recovery_member(
                    field="performance_mode",
                    member_id="performance",
                    original_value=None,
                    original_mode=state.performance_mode,
                    requested_value=None,
                    requested_mode="manual",
                    backend=control_backend,
                    native_unit="policy",
                    domain_id=None,
                    pstate_id=None,
                ),
            )
            settings["performance_mode"], modes["performance_mode"], units["performance_mode"] = (
                "manual",
                "manual",
                "policy",
            )
    return create_prepared_recovery_record(
        operation_id=operation_id,
        backend=control_backend,
        requested_settings=settings,
        requested_modes=modes,
        requested_units=units,
        members=tuple(members),
        target=state.device,
    )


def _clock_target(
    table: AmdOverdriveObservation, field: str, requested: JSONValue, mode: JSONValue
) -> int:
    limits = table.adjustable_range(field)
    if limits is None:
        raise StateError("AMD configured clock maximum and range are unavailable.")
    if mode == "auto":
        if field != "core_clock" or table.core_offset is None:
            raise StateError("AMD native clock reset defaults are not observable before effects.")
        return 0
    return require_int_in_range_strict(
        requested,
        minimum=limits[0],
        maximum=limits[1],
        error_message="AMD clock target is outside actual constraints.",
    )


def _raise_missing_monitor_facility(state: AmdNativeControlState, facility: str) -> NoReturn:
    if state.monitor_observed:
        raise GPUControlUnsupportedError(f"AMD driver publishes no {facility} control.")
    raise StateError(f"AMD actual {facility} facility is unavailable.")
