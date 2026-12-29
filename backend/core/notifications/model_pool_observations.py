"""SoAI - Ordered model pool notification observations [backend/core/notifications/model_pool_observations.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from core.errors.error_types import ErrorType

__all__ = ("ModelPoolObservation", "POOL_OPERATIONAL_ERROR_TYPES")

POOL_OPERATIONAL_ERROR_TYPES = frozenset(
    {
        ErrorType.SERVER_ERROR,
        ErrorType.TIMEOUT_ERROR,
        ErrorType.SERVICE_UNAVAILABLE,
        ErrorType.PLUGIN_UNAVAILABLE,
        ErrorType.PLUGIN_QUARANTINED,
        ErrorType.INFERENCE_ERROR,
        ErrorType.INVALID_STREAM,
        ErrorType.ACCELERATOR_MEMORY_EXHAUSTED,
        ErrorType.SYSTEM_MEMORY_EXHAUSTED,
    }
)


@dataclass(frozen=True, slots=True)
class ModelPoolObservation:
    pool_id: str
    configuration_identity: str
    source_generation: str
    sequence: int
    outcome: Literal["exhausted", "executed", "retired"]
    execution_started_sequence: int | None = None
    task_id: str | None = None
