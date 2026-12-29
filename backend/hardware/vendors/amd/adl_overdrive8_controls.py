"""SoAI - ADL OverDrive 8 clocks, power limit and fan curve [backend/hardware/vendors/amd/adl_overdrive8_controls.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.errors.exceptions import StateError, ValidationError
from core.hardware.gpu_control_operation_types import GPUControlUnsupportedError
from core.validation.strict_integer import is_strict_int
from hardware.vendors.amd.adl_observations import AdlFieldControl, AdlFieldMember

if TYPE_CHECKING:
    from hardware.vendors.amd.adl_observations import AdlControlObservation
    from hardware.vendors.amd.adl_session import AdlSession

__all__ = (
    "overdrive8_field_targets",
    "read_overdrive8_field",
    "write_overdrive8_field",
)

_SINGLE_FEATURES = (
    ("core_clock", 0, 0x1, "MHz", 0),
    ("mem_clock", 8, 0x4, "MHz", 0),
    ("power_limit", 9, 0x8, "%", 100),
)
_FAN_CURVE_BIT = 0x2000
_ZERO_RPM_BIT = 0x200
_ZERO_RPM_INDEX = 15
_CURVE_TEMPERATURE_INDEXES = (19, 21, 23, 25, 27)
_CURVE_SPEED_INDEXES = (20, 22, 24, 26, 28)


def read_overdrive8_field(observation: AdlControlObservation, field: str) -> AdlFieldControl:
    if field == "fan_speed":
        return _read_fan_curve(observation)
    for name, index, capability_bit, unit, public_base in _SINGLE_FEATURES:
        if field == name:
            member = _read_feature(observation, index, capability_bit, unit, public_base)
            if member.default is None or member.value is None:
                raise ValidationError("ADL native feature lost its configured value.")
            return AdlFieldControl(
                unit,
                member.minimum + public_base,
                member.maximum + public_base,
                observation.features[index].default + public_base,
                member.value + public_base,
                None,
                (member,),
            )
    raise ValidationError("ADL public controls support only proved native quantities.")


def overdrive8_field_targets(
    control: AdlFieldControl, field: str, requested: int | None
) -> tuple[tuple[int | None, int | None], ...]:
    targets: list[tuple[int | None, int | None]] = []
    for member in control.members:
        target = member.default
        if requested is not None:
            index = int(member.member_id.removeprefix("od8:"))
            if index == _ZERO_RPM_INDEX:
                target = 0
            elif index in _CURVE_SPEED_INDEXES:
                target = requested
            elif field != "fan_speed":
                target = requested - control.minimum + member.minimum
        targets.append((target, None))
    return tuple(targets)


def write_overdrive8_field(
    session: AdlSession,
    observation: AdlControlObservation,
    control: AdlFieldControl,
    targets: tuple[int | None, ...],
) -> tuple[int, ...]:
    settings: list[tuple[int, int]] = []
    for member, value in zip(control.members, targets, strict=True):
        if value is None:
            raise ValidationError("ADL native feature requires a frozen integer target.")
        settings.append((int(member.member_id.removeprefix("od8:")), value))
    return (session.write_settings(observation, tuple(settings)),)


def _read_feature(
    observation: AdlControlObservation,
    index: int,
    capability_bit: int,
    unit: str,
    public_base: int | None = None,
) -> AdlFieldMember:
    if not observation.capabilities & capability_bit:
        raise GPUControlUnsupportedError("ADL driver does not publish this control.")
    if index >= len(observation.features) or index >= len(observation.current):
        raise StateError("ADL selected feature is absent from its actual native arrays.")
    bounds, current = observation.features[index], observation.current[index]
    if bounds.feature_bit != capability_bit:
        raise StateError("ADL selected feature capability is unavailable.")
    values = (bounds.minimum, bounds.maximum, bounds.default, current)
    clock_offset = public_base == 0 and bounds.minimum < 0 == bounds.default
    lowest_value = bounds.minimum if clock_offset else 0
    if public_base is not None and not clock_offset:
        lowest_value = 1 - public_base
    if any(not is_strict_int(value) or not lowest_value <= value < 2**31 for value in values):
        raise ValidationError("ADL feature values are outside their native signed-integer ABI.")
    if bounds.default > bounds.maximum:
        raise ValidationError("ADL native feature default conflicts with its actual range.")
    if not bounds.minimum <= current <= bounds.maximum:
        raise ValidationError("ADL observed configured feature is outside its actual range.")
    return AdlFieldMember(
        f"od8:{index}",
        unit,
        bounds.minimum,
        bounds.maximum,
        current,
        None,
        max(bounds.default, bounds.minimum),
    )


def _read_fan_curve(observation: AdlControlObservation) -> AdlFieldControl:
    zero_rpm = (
        (_read_feature(observation, _ZERO_RPM_INDEX, _ZERO_RPM_BIT, "state"),)
        if observation.capabilities & _FAN_CURVE_BIT and observation.capabilities & _ZERO_RPM_BIT
        else ()
    )
    temperatures = tuple(
        _read_feature(observation, index, _FAN_CURVE_BIT, "C")
        for index in _CURVE_TEMPERATURE_INDEXES
    )
    speeds = tuple(
        _read_feature(observation, index, _FAN_CURVE_BIT, "%") for index in _CURVE_SPEED_INDEXES
    )
    members = (*zero_rpm, *temperatures, *speeds)
    minimum = max(member.minimum for member in speeds)
    maximum = min(member.maximum for member in speeds)
    if not minimum < maximum <= 100:
        raise ValidationError("ADL fan curve has no public percentage range.")
    automatic = all(member.value == member.default for member in members)
    configured = {member.value for member in speeds}
    constant = len(configured) == 1 and all(member.value == 0 for member in zero_rpm)
    return AdlFieldControl(
        "%",
        minimum,
        maximum,
        None,
        speeds[0].value if constant and not automatic else None,
        automatic,
        members,
    )
