"""SoAI - Bounded physically selected Intel GPU tools observations [backend/hardware/vendors/intel/i915_tool_telemetry.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from csv import Error, reader
from io import StringIO
from shutil import which

from core.errors.exceptions import StateError, ValidationError
from core.system.protocols import CommandExecutorProtocol
from core.types.json import JSONDict
from core.validation.numbers import coerce_float_from_json, coerce_optional_float_from_json
from hardware.vendors.command_probe import JsonCommandProbeState, run_json_command_probe

__all__ = ("read_i915_tool_telemetry",)

MAX_SAMPLE_BYTES = 1_048_576


def read_i915_tool_telemetry(device_directory: str, executor: CommandExecutorProtocol) -> JSONDict:
    executable = which("intel_gpu_top")
    if executable is None:
        return {}
    selector = f"sys:{device_directory}"
    result = executor.execute(
        ["env", "LC_ALL=C", executable, "-d", selector, "-c", "-s", "300", "-n", "2", "-o", "-"],
        timeout=2,
        shell=False,
        use_sudo=False,
    )
    if result.return_code == 0:
        return _read_finite_sample(result.stdout)
    if any(
        line.endswith(("invalid option -- 'c'", "invalid option -- 'n'"))
        for line in result.stderr.splitlines()
    ):
        return _read_legacy_sample(selector, executable, executor)
    if "Permission denied" in result.stderr:
        raise PermissionError("Intel GPU tools requires permission to observe the selected device.")
    raise StateError(
        "Intel GPU tools sensor query failed.", details={"return_code": result.return_code}
    )


def _read_finite_sample(output: str) -> JSONDict:
    if len(output) > MAX_SAMPLE_BYTES:
        raise ValidationError("Intel GPU tools observation exceeds its bounded input size.")
    with StringIO(output) as source:
        try:
            rows = list(reader(source, strict=True))
        except Error as exception:
            raise ValidationError("Intel GPU tools returned malformed CSV.") from exception
    if len(rows) != 3:
        raise ValidationError("Intel GPU tools sample has no completed observation.")
    header, first_sample, completed_sample = rows
    if (
        len(header) != len(set(header))
        or len(header) != len(first_sample)
        or len(header) != len(completed_sample)
    ):
        raise ValidationError("Intel GPU tools sample columns are incomplete or ambiguous.")
    columns = dict(zip(header, completed_sample, strict=True))
    busy_readings = [
        busy
        for column in ("RCS %", "CCS %")
        if (busy := coerce_optional_float_from_json(columns.get(column))) is not None
        and 0 <= busy <= 100
    ]
    metrics: JSONDict = {}
    if busy_readings:
        metrics["utilization"] = max(busy_readings)
    watts = coerce_optional_float_from_json(columns.get("Power W gpu"))
    if watts is not None and watts >= 0:
        metrics["power_draw_watts"] = watts
    return metrics


def _read_legacy_sample(
    selector: str, executable: str, executor: CommandExecutorProtocol
) -> JSONDict:
    deadline_command = which("timeout")
    if deadline_command is None:
        return {}
    result = run_json_command_probe(
        executor,
        [
            deadline_command,
            "--signal=INT",
            "--kill-after=1",
            "--preserve-status",
            "2",
            executable,
            "-d",
            selector,
            "-J",
            "-s",
            "1000",
            "-o",
            "-",
        ],
        timeout=5,
        use_sudo=False,
        json_field="Intel GPU tools sample",
    )
    if result.state == JsonCommandProbeState.PERMISSION_DENIED:
        raise PermissionError("Intel GPU tools requires permission to observe the selected device.")
    if result.state != JsonCommandProbeState.OBSERVED:
        raise StateError(
            "Intel GPU tools sensor query failed.",
            details=result.private_details,
            cause=result.failure,
        )
    if len(result.stdout) > MAX_SAMPLE_BYTES:
        raise ValidationError("Intel GPU tools observation exceeds its bounded input size.")
    payload = result.payload
    if not isinstance(payload, list) or not payload or not isinstance(payload[-1], dict):
        raise ValidationError("Intel GPU tools sample has no completed observation.")
    sample = payload[-1]
    metrics: JSONDict = {}
    engines = sample.get("engines")
    render = engines.get("Render/3D") if isinstance(engines, dict) else None
    if isinstance(render, dict) and render.get("unit") == "%":
        busy = coerce_float_from_json(
            render.get("busy"), default=None, allow_bool=False, allow_nonfinite=False
        )
        if busy is not None and 0 <= busy <= 100:
            metrics["utilization"] = busy
    power = sample.get("power")
    if isinstance(power, dict) and power.get("unit") == "W":
        watts = coerce_float_from_json(
            power.get("GPU"), default=None, allow_bool=False, allow_nonfinite=False
        )
        if watts is not None and watts >= 0:
            metrics["power_draw_watts"] = watts
    return metrics
