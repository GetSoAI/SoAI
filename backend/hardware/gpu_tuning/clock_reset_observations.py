"""SoAI - Observed defaults across manual application clock changes [backend/hardware/gpu_tuning/clock_reset_observations.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import threading
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING

from core.validation.strict_integer import is_strict_int
from hardware.gpu_tuning.setting_capabilities import setting_descriptor_for_key

if TYPE_CHECKING:
    from core.hardware.gpu_physical_identity import GPUPhysicalIdentity
    from core.hardware.gpu_recovery_records import GPURecoveryMember, GPURecoveryRecord
    from core.types.json import JSONDict

__all__ = ("ClockResetObservation", "ClockResetObservations")


@dataclass(frozen=True, slots=True)
class ClockResetObservation:
    identity: GPUPhysicalIdentity
    member_id: str
    field: str
    default: int
    configured: int

    def matches(self, record: GPURecoveryRecord, member: GPURecoveryMember) -> bool:
        return (
            self.identity == record.physical_identity
            and self.member_id == member.member_id
            and self.field == member.field
            and self.configured == member.original_value
        )


@dataclass(slots=True)
class ClockResetObservations:
    _applied: dict[tuple[str, str], ClockResetObservation] = field(
        default_factory=dict[tuple[str, str], ClockResetObservation]
    )
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def prepare(
        self, record: GPURecoveryRecord, capabilities: JSONDict
    ) -> tuple[GPURecoveryRecord, tuple[ClockResetObservation, ...]]:
        intent = record.commit_intent
        if intent is None:
            return record, ()
        observations: list[ClockResetObservation] = []
        members = list(record.members)
        settings = dict(record.requested_settings)
        with self._lock:
            for index, member in enumerate(members):
                if member.field not in intent.user_fields or member.field not in (
                    "core_clock",
                    "mem_clock",
                ):
                    continue
                if member.backend != "nvml" or member.member_id != "application_clocks":
                    continue
                original, target = member.original_value, member.requested_value
                if not is_strict_int(original) or not is_strict_int(target):
                    continue
                previous = self._applied.get((record.device_id, member.field))
                if previous is not None and not previous.matches(record, member):
                    previous = None
                if record.requested_modes[member.field] == "auto":
                    if previous is not None and target == original:
                        members[index] = replace(member, requested_value=previous.default)
                        settings[member.field] = previous.default
                    continue
                descriptor = setting_descriptor_for_key(member.field)
                capability = capabilities.get(descriptor.caps_key) if descriptor else None
                if not isinstance(capability, dict) or capability.get("supported") is not True:
                    continue
                if (
                    capability.get("control_backend") not in ("nvml", "nvidia_nvml")
                    or capability.get("current") != original
                    or capability.get("clock_control_type") != "application_clocks"
                ):
                    continue
                observed = capability.get("default")
                if not is_strict_int(observed) or observed <= 0:
                    continue
                if previous is not None and observed == original:
                    observed = previous.default
                if observed != original and (previous is None or observed != previous.default):
                    continue
                if target != observed:
                    observations.append(
                        ClockResetObservation(
                            record.physical_identity,
                            member.member_id,
                            member.field,
                            observed,
                            target,
                        )
                    )
        return replace(record, members=tuple(members), requested_settings=settings), tuple(
            observations
        )

    def acknowledge(
        self, record: GPURecoveryRecord, observations: tuple[ClockResetObservation, ...]
    ) -> None:
        if record.commit_intent is None:
            return
        with self._lock:
            for name in record.commit_intent.user_fields:
                self._applied.pop((record.device_id, name), None)
            for observation in observations:
                self._applied[record.device_id, observation.field] = observation

    def confirmed_application_resets(self, record: GPURecoveryRecord) -> tuple[str, ...]:
        with self._lock:
            return tuple(
                member.field
                for member in record.members
                if member.backend == "nvml"
                and member.member_id == "application_clocks"
                and record.requested_modes[member.field] == "auto"
                and (previous := self._applied.get((record.device_id, member.field))) is not None
                and previous.matches(record, member)
                and previous.default == member.requested_value
            )
