"""SoAI - ADL adapter, feature and per-field control observations [backend/hardware/vendors/amd/adl_observations.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable

__all__ = (
    "AdlAdapterObservation",
    "AdlControlObservation",
    "AdlFeatureObservation",
    "AdlFieldControl",
    "AdlFieldMember",
    "AdlPerformanceDomain",
    "AdlPerformanceLevel",
    "AdlPerformanceObservation",
    "AdlThermalFanObservation",
    "with_factory_defaults",
)


@dataclass(frozen=True, slots=True)
class AdlAdapterObservation:
    adapter_index: int
    bus: int
    device: int
    function: int
    vendor: int
    present: bool
    exists: bool
    udid: str
    pnp_instance: str


@dataclass(frozen=True, slots=True)
class AdlFeatureObservation:
    feature_bit: int
    minimum: int
    maximum: int
    default: int


@dataclass(frozen=True, slots=True)
class AdlPerformanceLevel:
    index: int
    clock: int
    voltage: int
    enabled: bool
    control: int


@dataclass(frozen=True, slots=True)
class AdlPerformanceDomain:
    minimum: int
    maximum: int
    level_count: int
    levels: tuple[AdlPerformanceLevel, ...]
    defaults: tuple[AdlPerformanceLevel, ...]


@dataclass(frozen=True, slots=True)
class AdlPerformanceObservation:
    core: AdlPerformanceDomain | None
    memory: AdlPerformanceDomain | None
    power: AdlFeatureObservation | None
    power_percent: int
    maximum_temperature: int


@dataclass(frozen=True, slots=True)
class AdlThermalFanObservation:
    controller: int
    minimum: int
    maximum: int
    configured: int | None


@dataclass(frozen=True, slots=True)
class AdlControlObservation:
    adapter: AdlAdapterObservation
    capabilities: int
    features: tuple[AdlFeatureObservation, ...]
    current: tuple[int, ...]
    performance: AdlPerformanceObservation | None = None
    thermal_fans: tuple[AdlThermalFanObservation, ...] = ()


@dataclass(frozen=True, slots=True)
class AdlFieldMember:
    member_id: str
    unit: str
    minimum: int
    maximum: int
    value: int | None
    mode: int | None
    default: int | None


@dataclass(frozen=True, slots=True)
class AdlFieldControl:
    unit: str
    minimum: int
    maximum: int
    default: int | None
    configured: int | None
    automatic: bool | None
    members: tuple[AdlFieldMember, ...]


def with_factory_defaults(
    adapter: AdlAdapterObservation,
    features: tuple[AdlFeatureObservation, ...],
    remember_until_restart: Callable[[str, str], str] | None,
) -> tuple[AdlFeatureObservation, ...]:
    if remember_until_restart is None:
        return features
    remembered = remember_until_restart(
        f"{adapter.pnp_instance}|{len(features)}",
        ",".join(str(feature.default) for feature in features),
    )
    return tuple(
        replace(feature, default=int(default))
        for feature, default in zip(features, remembered.split(","), strict=True)
    )
