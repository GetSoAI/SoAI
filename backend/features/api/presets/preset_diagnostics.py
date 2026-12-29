"""SoAI - Rate-limited preset integrity diagnostics [backend/features/api/presets/preset_diagnostics.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import logging
import threading
import time
from collections import OrderedDict
from typing import TYPE_CHECKING

from core.logging.trace import get_logger

if TYPE_CHECKING:
    from core.presets.contracts import PresetScope

__all__ = ("PresetIntegrityDiagnostics",)

_DIAGNOSTIC_INTERVAL_SECONDS = 60.0
_DIAGNOSTIC_USER_LIMIT = 256
LOGGER_NAME = "SoAI.features.api.preset_diagnostics"


class PresetIntegrityDiagnostics:
    def __init__(self, scope: PresetScope) -> None:
        self._message = (
            f"{scope.capitalize()} preset library contains structurally invalid records."
        )
        self._operation = f"{scope}_presets.list"
        self._lock = threading.Lock()
        self._times: OrderedDict[tuple[int, int], float] = OrderedDict()
        self._logger = get_logger(LOGGER_NAME)

    def log(self, *, user_id: int, invalid_count: int, trace_id: str | None) -> None:
        if invalid_count <= 0:
            return
        now = time.monotonic()
        diagnostic_key = (user_id, invalid_count)
        with self._lock:
            previous = self._times.get(diagnostic_key)
            if previous is not None and now - previous < _DIAGNOSTIC_INTERVAL_SECONDS:
                return
            self._times[diagnostic_key] = now
            self._times.move_to_end(diagnostic_key)
            while len(self._times) > _DIAGNOSTIC_USER_LIMIT:
                self._times.popitem(last=False)
        self._logger.log(
            logging.ERROR,
            self._message,
            extra={
                "operation": self._operation,
                "trace_id": trace_id,
                "user_id": user_id,
                "structurally_invalid_count": invalid_count,
            },
        )
