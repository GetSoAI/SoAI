"""SoAI - NVIDIA settings capability collection [backend/hardware/vendors/nvidia/nvidia_settings_capabilities.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.concurrency.deadlines import MonotonicDeadline, deadline_after
from core.errors.exception_logging import log_handled_exception
from core.errors.exceptions import StateError, ValidationError
from core.errors.recoverable_exceptions import RECOVERABLE_EXCEPTIONS
from core.validation.strict_numbers import require_int_in_range_strict
from hardware.gpu_capabilities.payloads import (
    mark_control_capability_unsupported,
    read_control_capability_section,
    update_control_capability_section,
)
from hardware.gpu_inventory.physical_binding import resolve_gpu_physical_binding
from hardware.vendors.nvidia.settings_control_queries import (
    NvidiaSettingsAttribute,
    NvidiaSettingsSession,
    parse_settings_attribute,
    query_settings_fans,
    query_settings_output,
    query_settings_performance_modes,
    read_settings_graphics_baseline,
)
from hardware.vendors.nvidia.settings_physical_binding import acquire_settings_physical_binding
from hardware.vendors.nvidia.smi import NvidiaSettingsController

if TYPE_CHECKING:
    from collections.abc import Mapping

    from core.logging.protocols import TraceLogger
    from core.types.json import JSONDict
    from hardware.vendors.nvidia.settings_control_queries import NvidiaSettingsPerformanceMode

OPERATION_HARDWARE_NVIDIA_SETTINGS_CAPABILITIES = "hardware.nvidia.settings.capabilities"
OPERATION_HARDWARE_NVIDIA_SETTINGS_CLOCK_CAPABILITIES = (
    "hardware.nvidia.settings.clock_capabilities"
)
OPERATION_HARDWARE_NVIDIA_SETTINGS_FAN_CAPABILITIES = "hardware.nvidia.settings.fan_capabilities"


__all__ = ("apply_nvidia_settings_capabilities",)

SETTINGS_QUERY_EXCEPTIONS: tuple[type[Exception], ...] = (
    StateError,
    ValidationError,
    OSError,
    *RECOVERABLE_EXCEPTIONS,
)


def apply_nvidia_settings_capabilities(
    logger: TraceLogger,
    gpu_caps: JSONDict,
    *,
    controller: NvidiaSettingsController,
    selected_gpu: JSONDict | None,
    deadline: MonotonicDeadline | None = None,
) -> bool:
    if all(
        read_control_capability_section(gpu_caps, key).get("supported") is True
        for key in ("core_clock_mhz", "mem_clock_mhz", "fan_speed_percent")
    ):
        return False
    operation_deadline = deadline or deadline_after(10.0)
    with controller.probe_environment(operation_deadline) as env:
        if env is None:
            _mark_probe_failure(gpu_caps, "core_clock_mhz", "x_display")
            _mark_probe_failure(gpu_caps, "mem_clock_mhz", "x_display")
            _mark_probe_failure(gpu_caps, "fan_speed_percent", "x_display")
            return False
        session = NvidiaSettingsSession(
            controller.native_query, env["DISPLAY"], env.get("XAUTHORITY")
        )
        try:
            if selected_gpu is None:
                raise StateError(
                    "NVIDIA settings capabilities require actual selected physical facts."
                )
            target = resolve_gpu_physical_binding(selected_gpu, [selected_gpu]).device
            if target is None:
                raise StateError("NVIDIA settings capability physical target is unproved.")
            bound = acquire_settings_physical_binding(
                session, target=target, deadline=operation_deadline
            )
        except SETTINGS_QUERY_EXCEPTIONS as exception:
            log_handled_exception(
                logger,
                exception,
                message="NVIDIA settings physical capability binding failed.",
                operation=OPERATION_HARDWARE_NVIDIA_SETTINGS_CAPABILITIES,
                level="trace",
            )
            for key in ("core_clock_mhz", "mem_clock_mhz", "fan_speed_percent"):
                _mark_probe_failure(
                    gpu_caps,
                    key,
                    "timeout" if isinstance(exception, TimeoutError) else "device_unavailable",
                )
            return False
        vendor_id = bound.native_gpu_id
        clock_keys = ("core_clock_mhz", "mem_clock_mhz")
        if any(
            read_control_capability_section(gpu_caps, key).get("supported") is not True
            for key in clock_keys
        ):
            try:
                performances = query_settings_performance_modes(
                    session, native_gpu_id=vendor_id, deadline=operation_deadline
                )
            except SETTINGS_QUERY_EXCEPTIONS as exception:
                log_handled_exception(
                    logger,
                    exception,
                    message="NVIDIA settings performance discovery failed.",
                    operation=OPERATION_HARDWARE_NVIDIA_SETTINGS_CLOCK_CAPABILITIES,
                    level="trace",
                )
                for key in clock_keys:
                    _mark_probe_failure(
                        gpu_caps,
                        key,
                        "timeout" if isinstance(exception, TimeoutError) else "device_unavailable",
                    )
            else:
                for caps_key, attribute in (
                    ("core_clock_mhz", "GPUGraphicsClockOffset"),
                    ("mem_clock_mhz", "GPUMemoryTransferRateOffset"),
                ):
                    _apply_clock_capability(
                        logger=logger,
                        session=session,
                        performances=performances,
                        deadline=operation_deadline,
                        vendor_id=vendor_id,
                        gpu_caps=gpu_caps,
                        caps_key=caps_key,
                        attribute=attribute,
                    )
        _apply_fan_capability(
            logger=logger,
            env=env,
            controller=controller,
            vendor_id=vendor_id,
            gpu_caps=gpu_caps,
            deadline=operation_deadline,
        )
        return True


def _apply_clock_capability(
    *,
    logger: TraceLogger,
    session: NvidiaSettingsSession,
    performances: tuple[NvidiaSettingsPerformanceMode, ...],
    deadline: MonotonicDeadline,
    vendor_id: int,
    gpu_caps: JSONDict,
    caps_key: str,
    attribute: str,
) -> None:
    if read_control_capability_section(gpu_caps, caps_key).get("supported") is True:
        return
    graphics = caps_key == "core_clock_mhz"
    available = tuple(
        performance
        for performance in performances
        if (performance.graphics_editable if graphics else performance.memory_transfer_editable)
        is not False
    )
    if not available:
        _mark_probe_failure(gpu_caps, caps_key, "unsupported_hardware")
        return
    selected = max(available, key=lambda performance: performance.level)
    automatic = True
    selected_attribute: NvidiaSettingsAttribute | None = None
    try:
        for performance in available:
            observed = parse_settings_attribute(
                query_settings_output(
                    session,
                    f"[gpu:{vendor_id}]/{attribute}[{performance.level}]",
                    deadline=deadline,
                ),
                attribute=attribute,
                target_type="gpu",
                target_id=vendor_id,
            )
            minimum, maximum = observed.minimum, observed.maximum
            if minimum is None or maximum is None:
                raise StateError("NVIDIA settings actual clock range is unavailable.")
            require_int_in_range_strict(
                observed.value,
                minimum=minimum,
                maximum=maximum,
                error_message="NVIDIA settings actual clock offset is invalid.",
            )
            automatic = automatic and minimum <= 0 <= maximum
            if performance == selected:
                selected_attribute = observed
        if selected_attribute is None:
            raise StateError("NVIDIA settings selected performance observation is unavailable.")
        minimum, maximum = selected_attribute.minimum, selected_attribute.maximum
        if minimum is None or maximum is None:
            raise StateError("NVIDIA settings selected clock range is unavailable.")
        baseline = (
            read_settings_graphics_baseline(selected, selected_attribute)
            if graphics and selected.graphics_maximum is not None
            else None
        )
        numeric = baseline is not None and minimum < maximum
        update_control_capability_section(
            gpu_caps,
            caps_key,
            {
                "current": baseline + selected_attribute.value if baseline is not None else None,
                "default": (
                    baseline
                    if baseline is not None
                    else read_control_capability_section(gpu_caps, caps_key).get("default")
                ),
                "min": baseline + minimum if baseline is not None else None,
                "max": baseline + maximum if baseline is not None else None,
                "offset_min": minimum if graphics else None,
                "offset_max": maximum if graphics else None,
                "perf_level": selected.level,
                "supported": numeric or automatic,
                "numeric_supported": numeric,
                "auto_supported": automatic,
                "via_nvidia_settings": True,
            },
        )
    except SETTINGS_QUERY_EXCEPTIONS as exception:
        log_handled_exception(
            logger,
            exception,
            message="NVIDIA settings clock capability query failed.",
            operation=OPERATION_HARDWARE_NVIDIA_SETTINGS_CLOCK_CAPABILITIES,
            level="trace",
        )
        _mark_probe_failure(
            gpu_caps,
            caps_key,
            "timeout" if isinstance(exception, TimeoutError) else "device_unavailable",
        )


def _apply_fan_capability(
    *,
    logger: TraceLogger,
    env: Mapping[str, str],
    controller: NvidiaSettingsController,
    deadline: MonotonicDeadline,
    vendor_id: int,
    gpu_caps: JSONDict,
) -> None:
    if read_control_capability_section(gpu_caps, "fan_speed_percent").get("supported") is True:
        return
    if deadline.remaining_seconds() < 1:
        _mark_probe_failure(gpu_caps, "fan_speed_percent", "timeout")
        return
    try:
        session = NvidiaSettingsSession(
            controller.native_query, env["DISPLAY"], env.get("XAUTHORITY")
        )
        state = parse_settings_attribute(
            query_settings_output(
                session, f"[gpu:{vendor_id}]/GPUFanControlState", deadline=deadline
            ),
            attribute="GPUFanControlState",
            target_type="gpu",
            target_id=vendor_id,
        ).value
        if state not in (0, 1):
            raise ValidationError("NVIDIA settings actual fan policy is invalid.")
        fans = query_settings_fans(session, native_gpu_id=vendor_id, deadline=deadline)
        minimum = max(fan.attribute.minimum for fan in fans if fan.attribute.minimum is not None)
        maximum = min(fan.attribute.maximum for fan in fans if fan.attribute.maximum is not None)
        if minimum > maximum:
            raise ValidationError("NVIDIA settings related fan ranges have no shared target.")
        targets = {fan.attribute.value for fan in fans}
        if state == 1 and any(
            fan.attribute.minimum is None
            or fan.attribute.maximum is None
            or not fan.attribute.minimum <= fan.attribute.value <= fan.attribute.maximum
            for fan in fans
        ):
            raise ValidationError("NVIDIA settings manual fan target is invalid.")
        if deadline.expired():
            raise TimeoutError("NVIDIA settings fan capability deadline expired.")
        update_control_capability_section(
            gpu_caps,
            "fan_speed_percent",
            {
                "current": next(iter(targets)) if state == 1 and len(targets) == 1 else None,
                "min": minimum,
                "max": maximum,
                "mode": "manual" if state == 1 else "auto",
                "supported": True,
                "via_nvidia_settings": True,
            },
        )
    except SETTINGS_QUERY_EXCEPTIONS as exception:
        log_handled_exception(
            logger,
            exception,
            message="NVIDIA related fan capability query failed.",
            operation=OPERATION_HARDWARE_NVIDIA_SETTINGS_FAN_CAPABILITIES,
            level="trace",
        )
        _mark_probe_failure(
            gpu_caps,
            "fan_speed_percent",
            "timeout" if isinstance(exception, TimeoutError) else "device_unavailable",
        )


def _mark_probe_failure(gpu_caps: JSONDict, caps_key: str, reason: str | None) -> None:
    if read_control_capability_section(gpu_caps, caps_key).get("supported") is not True:
        update_control_capability_section(
            gpu_caps,
            caps_key,
            {"current": None, "numeric_supported": False, "auto_supported": False},
        )
    mark_control_capability_unsupported(
        gpu_caps,
        caps_key,
        reason or "device_unavailable",
        force=False,
    )
