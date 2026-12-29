"""SoAI - Bootstrap console output helpers [backend/core/bootstrap/launch_console.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sys
from datetime import UTC, datetime

__all__ = (
    "emit",
    "now_timestamp",
    "runtime_import_failure_message",
)


def now_timestamp() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def emit(level: str, message: str) -> None:
    sys.stderr.write(f"{now_timestamp()} - [SoAI/Launcher] - {level} - {message}\n")
    sys.stderr.flush()


def runtime_import_failure_message(module_name: str | None) -> str:
    dependency = (
        f"Required runtime module '{module_name}' cannot be imported."
        if module_name and all(part.isidentifier() for part in module_name.split("."))
        else "A required runtime dependency cannot be imported."
    )
    return f"{dependency} Repair the installed managed runtime before retrying."
