"""SoAI - Complete AMD configured clock domains and mutable native table grammar [backend/hardware/vendors/amd/overdrive_observations.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import re
from dataclasses import dataclass

from core.errors.exceptions import ValidationError

__all__ = (
    "AmdOverdriveObservation",
    "parse_amd_overdrive_observation",
)


_CORE_OFFSET_RANGE = "SCLK_OFFSET"
_CORE_OFFSET_SECTION = "OD_SCLK_OFFSET"
_VOLTAGE_OFFSET_SECTION = "OD_VDDGFX_OFFSET"


@dataclass(frozen=True, slots=True)
class AmdOverdriveObservation:
    sclk_levels: tuple[tuple[int, int], ...]
    mclk_levels: tuple[tuple[int, int], ...]
    ranges: tuple[tuple[str, int, int], ...]
    additional_rows: tuple[str, ...]
    path: str
    core_offset: int | None = None

    def adjustable_range(self, field: str) -> tuple[int, int] | None:
        if self.additional_rows:
            return None
        limits = {name: (minimum, maximum) for name, minimum, maximum in self.ranges}
        if field == "core_clock" and self.core_offset is not None:
            return limits.get(_CORE_OFFSET_RANGE)
        range_name, levels = (
            ("SCLK", self.sclk_levels) if field == "core_clock" else ("MCLK", self.mclk_levels)
        )
        if range_name not in limits or not levels or levels[-1][0] != 1:
            return None
        minimum, maximum = limits[range_name]
        return max(minimum, levels[0][1]) if len(levels) == 2 else minimum, maximum


def parse_amd_overdrive_observation(output: str, path: str) -> AmdOverdriveObservation:
    clocks: dict[str, dict[int, int]] = {"OD_SCLK": {}, "OD_MCLK": {}}
    ranges: dict[str, tuple[int, int]] = {}
    additional: list[str] = []
    core_offset: int | None = None
    section = ""
    for raw in output.replace("\0", "\n").splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.endswith(":"):
            section = line.removesuffix(":")
            if section not in (
                *clocks,
                "OD_RANGE",
                _CORE_OFFSET_SECTION,
                _VOLTAGE_OFFSET_SECTION,
            ):
                additional.append(line)
            continue
        if section in clocks:
            match = re.fullmatch(r"(\d+):\s*(\d+)\s*M[Hh]z", line)
            if match is None:
                additional.append(line)
                continue
            index, value = int(match[1]), int(match[2])
            if index in clocks[section] or value <= 0:
                raise ValidationError("AMD actual clock member is duplicated or invalid.")
            clocks[section][index] = value
        elif section == _CORE_OFFSET_SECTION:
            match = re.fullmatch(r"(-?\d+)\s*M[Hh]z", line)
            if match is None or core_offset is not None:
                raise ValidationError("AMD core clock offset is duplicated or invalid.")
            core_offset = int(match[1])
        elif section == _VOLTAGE_OFFSET_SECTION:
            if re.fullmatch(r"-?\d+\s*m[Vv]", line) is None:
                additional.append(line)
        elif section == "OD_RANGE":
            if re.fullmatch(r"VDDGFX_OFFSET:\s*-?\d+\s*m[Vv]\s+-?\d+\s*m[Vv]", line):
                continue
            match = re.fullmatch(
                r"(SCLK|MCLK|SCLK_OFFSET):\s*(-?\d+)\s*M[Hh]z\s+(\d+)\s*M[Hh]z", line
            )
            if match is None:
                additional.append(line)
                continue
            field, minimum, maximum = match[1], int(match[2]), int(match[3])
            valid = minimum <= 0 <= maximum if field == _CORE_OFFSET_RANGE else 0 < minimum
            if field in ranges or not valid or minimum > maximum:
                raise ValidationError("AMD actual clock range is duplicated or invalid.")
            ranges[field] = minimum, maximum
        else:
            additional.append(line)
    return AmdOverdriveObservation(
        tuple(sorted(clocks["OD_SCLK"].items())),
        tuple(sorted(clocks["OD_MCLK"].items())),
        tuple((name, *limits) for name, limits in sorted(ranges.items())),
        tuple(additional),
        path,
        core_offset,
    )
