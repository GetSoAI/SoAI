"""SoAI - Automation concurrency limits [backend/core/automation/run_limits.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.config.numeric import coerce_positive_int
from core.config.protocols import ConfigProtocol

__all__ = ("load_max_concurrent_automation_runs_per_user",)


def load_max_concurrent_automation_runs_per_user(config: ConfigProtocol) -> int:
    return coerce_positive_int(
        config.get("AUTOMATION.MAX_CONCURRENT_RUNS_PER_USER"),
        default=1,
        minimum=1,
        label="AUTOMATION.MAX_CONCURRENT_RUNS_PER_USER",
    )
