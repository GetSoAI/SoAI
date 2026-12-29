"""SoAI - AMD configured fan counter and conversion observations [backend/hardware/vendors/amd/fan_controller_observations.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
import re
import sys
from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.errors.exceptions import StateError, ValidationError
from core.filesystem.open_files import open_text
from core.hardware.gpu_identity_normalization import normalize_observed_full_pci_bdf
from core.validation.strict_integer import is_strict_int
from hardware.vendors.amd.amdgpu_device_information import read_amdgpu_device_information

if TYPE_CHECKING:
    from core.hardware.gpu_physical_identity import GPUPhysicalDevice
    from core.system.protocols import CommandExecutorProtocol
    from hardware.vendors.amd.native_control_observations import AmdFanDomain

__all__ = ("AmdFanControllerInformation", "read_amdgpu_fan_controller")

_READ_CONTROLLER_SCRIPT = """
set -eu
printf 'NAME '; cat -- "$1/name"
printf 'POLICY '; cat -- "$3/pwm1_enable"
for name in fan1_min fan1_max; do
    printf 'RPM '
    if test -r "$3/$name"; then cat -- "$3/$name"; else printf 'unavailable\n'; fi
done
for offset in "$4" "$5" "$6" "$7" "$7" "$6" "$5" "$4"; do
    printf 'REGISTER '
    dd if="$1/$2" iflag=skip_bytes,count_bytes skip="$offset" count=4 status=none | od -An -v -tu1 -N4
done
printf 'POLICY '; cat -- "$3/pwm1_enable"
printf 'NAME '; cat -- "$1/name"
"""


@dataclass(frozen=True, slots=True)
class AmdFanControllerInformation:
    layout: str
    duty_scale: int
    reference_frequency_khz: int
    mode: int
    configured_counter: int | None
    rpm_range: tuple[int, int] | None


def read_amdgpu_fan_controller(
    executor: CommandExecutorProtocol, *, target: GPUPhysicalDevice, fan: AmdFanDomain
) -> AmdFanControllerInformation:
    if fan.curve is not None:
        speed = None if fan.curve.automatic else fan.curve.constant_speed()
        return AmdFanControllerInformation("fan_curve", 100, 0, fan.policy, speed, None)
    observed_pci = target.identity.pci_bdf_full
    pci = normalize_observed_full_pci_bdf(observed_pci) if observed_pci is not None else None
    if target.vendor != "amd" or not pci or fan.native_id != 1:
        raise ValidationError("AMD fan counters require their physical native controller.")
    device_path = f"/sys/bus/pci/devices/{observed_pci}"
    information = read_amdgpu_device_information(device_path, pci)
    base = None
    offsets: tuple[int, ...]
    if information.family in (120, 130):
        layout = "smu7"
        filename = "amdgpu_regs_smc"
        offsets = (0xC0300068, 0xC0300064, 0xC030006C, 0xC0300070)
        reference_frequency = information.counter_frequency_khz
    else:
        layout = "thm11"
        filename = "amdgpu_regs"
        base = _read_thm_base(device_path)
        offsets = tuple((base + offset) * 4 for offset in (0x68, 0x67, 0x69, 0x6A))
        reference_frequency = 25000
    result = executor.execute(
        [
            "sh",
            "-c",
            _READ_CONTROLLER_SCRIPT,
            "soai-amd-fan-query",
            f"/sys/kernel/debug/dri/{information.primary_minor}",
            filename,
            os.path.dirname(fan.path),
            *(str(offset) for offset in offsets),
        ],
        timeout=5,
        shell=False,
        use_sudo=True,
    )
    if (
        not is_strict_int(result.return_code)
        or not isinstance(result.stdout, str)
        or not isinstance(result.stderr, str)
    ):
        raise ValidationError("AMD fan counter response is malformed.")
    if result.return_code != 0:
        raise StateError(
            "AMD configured fan counters are unavailable.",
            details={"stdout": result.stdout, "stderr": result.stderr},
        )
    observation = _parse_controller_response(
        result.stdout, pci, fan.policy, layout, reference_frequency
    )
    if base is not None and _read_thm_base(device_path) != base:
        raise StateError("AMD fan controller base changed during observation.")
    if read_amdgpu_device_information(device_path, pci) != information:
        raise StateError("AMD fan device or clock authority changed during observation.")
    return observation


def _read_thm_base(device_path: str) -> int:
    directory = os.path.join(device_path, "ip_discovery", "die", "0", "3", "0")
    values: dict[str, int] = {}
    for name in (
        "hw_id",
        "num_instance",
        "major",
        "minor",
        "revision",
        "harvest",
        "num_base_addresses",
    ):
        with open_text(os.path.join(directory, name), encoding="ascii") as handle:
            raw = handle.read(64).strip()
        if re.fullmatch(r"(?:0x[0-9a-fA-F]+|[0-9]+)", raw) is None:
            raise ValidationError("AMD thermal controller discovery is malformed.")
        values[name] = int(raw, 16 if raw.startswith("0x") else 10)
    if (
        values["hw_id"],
        values["num_instance"],
        values["major"],
        values["minor"],
        values["harvest"],
    ) != (3, 0, 11, 0, 0) or not 1 <= values["num_base_addresses"] <= 16:
        raise StateError("AMD thermal controller register ABI is unavailable.")
    with open_text(os.path.join(directory, "base_addr"), encoding="ascii") as handle:
        addresses = handle.read(1024).splitlines()
    if len(addresses) != values["num_base_addresses"] or any(
        re.fullmatch(r"0x[0-9a-fA-F]{1,8}", value) is None for value in addresses
    ):
        raise ValidationError("AMD thermal controller address roster is malformed.")
    base = int(addresses[0], 16)
    if not 0 < base <= 0xFFFFFFFF - 0x6A:
        raise ValidationError("AMD thermal controller base is invalid.")
    return base


def _parse_controller_response(
    output: str, pci: str, policy: int, layout: str, reference_frequency: int
) -> AmdFanControllerInformation:
    lines = [line.strip() for line in output.splitlines()]
    if len(lines) != 14:
        raise ValidationError("AMD fan debug node contradicts its physical device.")
    for line in (lines[0], lines[-1]):
        identity = re.fullmatch(r"NAME amdgpu dev=(\S+) unique=(\S+)", line)
        if identity is None or any(
            not normalize_observed_full_pci_bdf(value)
            or normalize_observed_full_pci_bdf(value) != normalize_observed_full_pci_bdf(pci)
            for value in identity.groups()
        ):
            raise ValidationError("AMD fan debug node contradicts its physical device.")
    expected_policy = f"POLICY {policy}"
    if lines[1] != expected_policy or lines[-2] != expected_policy:
        raise StateError("AMD native fan policy changed during observation.")
    registers: list[int] = []
    for line in lines[4:12]:
        match = re.fullmatch(r"REGISTER\s+([0-9]+)\s+([0-9]+)\s+([0-9]+)\s+([0-9]+)", line)
        if match is None:
            raise ValidationError("AMD native fan register response is malformed.")
        values = [int(value) for value in match.groups()]
        if any(value > 255 for value in values):
            raise ValidationError("AMD native fan register byte is invalid.")
        registers.append(int.from_bytes(bytes(values), sys.byteorder))
    duty_scale = registers[0] & 255
    if duty_scale == 0 or duty_scale != registers[-1] & 255:
        raise StateError("AMD fan conversion scale is unavailable or changed.")
    mode = policy
    counter = None
    if policy == 1:
        mode = (registers[2] >> 11) & 7
        if mode not in (1, 5) or mode != (registers[5] >> 11) & 7:
            raise StateError("AMD manual fan controller mode is unavailable or changed.")
        if mode == 1:
            counter = registers[1] & 255
            if counter > duty_scale or counter != registers[6] & 255:
                raise StateError("AMD configured PWM target changed during observation.")
        else:
            counter = registers[3] >> 3
            if counter == 0 or counter != registers[4] >> 3:
                raise StateError("AMD configured RPM target changed during observation.")
    elif policy not in (0, 2):
        raise ValidationError("AMD fan policy is invalid.")
    rpm_range = _parse_rpm_range(lines[2:4])
    return AmdFanControllerInformation(
        layout, duty_scale, reference_frequency, mode, counter, rpm_range
    )


def _parse_rpm_range(lines: list[str]) -> tuple[int, int] | None:
    if "RPM unavailable" in lines:
        if any(
            line != "RPM unavailable" and re.fullmatch(r"RPM [0-9]+", line) is None
            for line in lines
        ):
            raise ValidationError("AMD fan RPM constraints are malformed.")
        return None
    values: list[int] = []
    for line in lines:
        match = re.fullmatch(r"RPM ([0-9]+)", line)
        if match is None:
            raise ValidationError("AMD fan RPM constraints are malformed.")
        values.append(int(match[1]))
    if not 0 <= values[0] < values[1] <= 0xFFFFFFFF:
        raise ValidationError("AMD fan RPM constraints are invalid.")
    return values[0], values[1]
