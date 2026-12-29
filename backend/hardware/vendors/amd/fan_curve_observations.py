"""SoAI - AMD firmware fan curve observations of RX 7000 and newer cards [backend/hardware/vendors/amd/fan_curve_observations.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import re
from dataclasses import dataclass

from core.errors.exceptions import StateError, ValidationError

__all__ = (
    "AmdFanCurveObservation",
    "parse_amd_fan_curve",
)


@dataclass(frozen=True, slots=True)
class AmdFanCurveObservation:
    points: tuple[tuple[int, int], ...]
    temperature_range: tuple[int, int]
    speed_range: tuple[int, int]

    @property
    def automatic(self) -> bool:
        return any(
            temperature < self.temperature_range[0] or speed < self.speed_range[0]
            for temperature, speed in self.points
        )

    def constant_speed(self) -> int:
        speeds = {speed for _, speed in self.points}
        if len(speeds) != 1:
            raise StateError("AMD fan curve of another tool has no single restorable speed.")
        return self.points[0][1]

    def constant_speed_commands(self, speed: int) -> tuple[str, ...]:
        lowest, highest = self.temperature_range
        last = len(self.points) - 1
        return tuple(
            f"{index} {lowest + (highest - lowest) * index // last} {speed}"
            for index in range(last + 1)
        )


def parse_amd_fan_curve(output: str) -> AmdFanCurveObservation:
    points = re.findall(r"^(\d+):\s*(\d+)C\s+(\d+)%\s*$", output, re.MULTILINE)
    temperatures = re.findall(
        r"^FAN_CURVE\(hotspot temp\):\s*(\d+)C\s+(\d+)C\s*$", output, re.MULTILINE
    )
    speeds = re.findall(r"^FAN_CURVE\(fan speed\):\s*(\d+)%\s+(\d+)%\s*$", output, re.MULTILINE)
    if (
        len(points) < 2
        or [int(point[0]) for point in points] != list(range(len(points)))
        or len(temperatures) != 1
        or len(speeds) != 1
    ):
        raise ValidationError("AMD fan curve response is malformed.")
    observation = AmdFanCurveObservation(
        tuple((int(point[1]), int(point[2])) for point in points),
        (int(temperatures[0][0]), int(temperatures[0][1])),
        (int(speeds[0][0]), int(speeds[0][1])),
    )
    if (
        observation.temperature_range[1] - observation.temperature_range[0] < len(points)
        or not observation.speed_range[0] < observation.speed_range[1] <= 100
        or any(speed > 100 for _, speed in observation.points)
    ):
        raise ValidationError("AMD fan curve constraints are invalid.")
    return observation
