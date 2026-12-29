"""SoAI - Strict fresh Windows physical acquisition [backend/hardware/gpu_inventory/windows_physical_acquisition.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.errors.exceptions import SoAIError, SoAITimeoutError, ValidationError
from core.errors.recoverable_exceptions import RECOVERABLE_EXCEPTIONS
from core.hardware.gpu_inventory_errors import gpu_inventory_query_failure
from core.hardware.gpu_physical_identity import GPUInventoryReadState
from core.hardware.windows_pnp_inventory import read_windows_display_devices
from core.validation.strings import coerce_optional_trimmed_str

if TYPE_CHECKING:
    from core.hardware.gpu_inventory_errors import GPUInventoryQueryFailureReason
    from core.types.json import JSONDict, JSONValue

__all__ = (
    "OPERATION",
    "WindowsPhysicalAcquisition",
    "read_windows_pnp_acquisition",
)

OPERATION = "hardware.gpu_inventory.windows_physical_acquisition"
PNP_QUERY_FAILURES: tuple[type[Exception], ...] = (
    *RECOVERABLE_EXCEPTIONS,
    OSError,
    ValidationError,
    UnicodeError,
)


@dataclass(frozen=True, slots=True)
class WindowsPhysicalAcquisition:
    records: tuple[JSONDict, ...]
    state: GPUInventoryReadState
    reason_code: str | None
    raw_output: str | None
    diagnostics: tuple[SoAIError, ...]
    source: str = "setupapi"


def read_windows_pnp_acquisition() -> WindowsPhysicalAcquisition:
    try:
        values: list[JSONValue] = list(read_windows_display_devices())
        records, diagnostics = _read_windows_records(values)
    except PNP_QUERY_FAILURES as exception:
        state = GPUInventoryReadState.QUERY_FAILED
        failure_reason: GPUInventoryQueryFailureReason = "query_unavailable"
        reason = "pnp_query_unavailable"
        if isinstance(exception, PermissionError):
            state = GPUInventoryReadState.PERMISSION_DENIED
            failure_reason = "permission_denied"
        elif isinstance(exception, FileNotFoundError):
            state = GPUInventoryReadState.RUNTIME_UNAVAILABLE
            failure_reason = "runtime_unavailable"
        elif isinstance(exception, ValidationError | UnicodeError):
            state = GPUInventoryReadState.INVALID_RESPONSE
            failure_reason = "invalid_response"
            reason = "pnp_response_invalid"
        elif isinstance(exception, TimeoutError | SoAITimeoutError):
            failure_reason = "native_timeout"
            reason = "pnp_query_timeout"
        error = gpu_inventory_query_failure(failure_reason, cause=exception)
        return WindowsPhysicalAcquisition((), state, reason, None, (error,), "setupapi")
    return WindowsPhysicalAcquisition(
        tuple(records),
        GPUInventoryReadState.INVALID_RESPONSE if diagnostics else GPUInventoryReadState.OBSERVED,
        "pnp_response_invalid" if diagnostics else None,
        None,
        diagnostics,
        "setupapi",
    )


def _read_windows_records(parsed: JSONValue) -> tuple[list[JSONDict], tuple[SoAIError, ...]]:
    records: list[JSONDict] = []
    diagnostics: list[SoAIError] = []
    identifiers: set[str] = set()
    for row in parsed if isinstance(parsed, list) else [parsed]:
        identifier = None
        if isinstance(row, dict):
            identifier = coerce_optional_trimmed_str(
                row.get("PNPDeviceID")
            ) or coerce_optional_trimmed_str(row.get("DeviceID"))
        if (
            not isinstance(row, dict)
            or identifier is None
            or identifier.casefold() in identifiers
            or any(
                row.get(field) is not None and not isinstance(row[field], str)
                for field in ("PNPDeviceID", "DeviceID", "Name")
            )
        ):
            diagnostics.append(
                ValidationError(
                    "Windows GPU inventory row is invalid or duplicated.",
                    operation=OPERATION,
                    details={"raw_row": row},
                )
            )
            continue
        identifiers.add(identifier.casefold())
        records.append(row)
    return records, tuple(diagnostics)
