"""SoAI - ADL per-field control dispatch across AMD generations [backend/hardware/vendors/amd/adl_field_controls.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from hardware.vendors.amd.adl_legacy_controls import (
    legacy_field_targets,
    read_legacy_field,
    write_legacy_field,
)
from hardware.vendors.amd.adl_overdrive8_controls import (
    overdrive8_field_targets,
    read_overdrive8_field,
    write_overdrive8_field,
)

if TYPE_CHECKING:
    from hardware.vendors.amd.adl_observations import AdlControlObservation, AdlFieldControl
    from hardware.vendors.amd.adl_session import AdlSession

__all__ = (
    "ADL_CONTROL_FIELDS",
    "adl_field_targets",
    "read_adl_field",
    "write_adl_field",
)

ADL_CONTROL_FIELDS = (
    ("core_clock", "core_clock_mhz"),
    ("mem_clock", "mem_clock_mhz"),
    ("power_limit", "power_limit_watts"),
    ("fan_speed", "fan_speed_percent"),
)


def read_adl_field(observation: AdlControlObservation, field: str) -> AdlFieldControl:
    if observation.features:
        return read_overdrive8_field(observation, field)
    return read_legacy_field(observation, field)


def adl_field_targets(
    observation: AdlControlObservation,
    control: AdlFieldControl,
    field: str,
    requested: int | None,
) -> tuple[tuple[int | None, int | None], ...]:
    if observation.features:
        return overdrive8_field_targets(control, field, requested)
    return legacy_field_targets(control, field, requested)


def write_adl_field(
    session: AdlSession,
    observation: AdlControlObservation,
    field: str,
    targets: tuple[int | None, ...],
) -> tuple[int, ...]:
    if observation.features:
        return write_overdrive8_field(
            session, observation, read_overdrive8_field(observation, field), targets
        )
    return write_legacy_field(session, observation, field, targets)
