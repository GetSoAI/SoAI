"""SoAI - Read-only Linux runtime package qualification [backend/core/bootstrap/linux_runtime_inspection.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os

from core.platform.os import is_linux
from core.system.commands import run_argv_capture
from core.timing.constants import INTERACTIVE_TIMEOUT_SEC

__all__ = ("linux_runtime_packages_are_current",)

_INSPECTION_SCRIPT = """set -eu
SOAI_LAUNCHER_MODULE_DIR="$1"
source "$SOAI_LAUNCHER_MODULE_DIR/runtime_environment.sh"
source "$SOAI_LAUNCHER_MODULE_DIR/runtime_environment_sqlite.sh"
source "$SOAI_LAUNCHER_MODULE_DIR/runtime_environment_tesseract.sh"
source "$SOAI_LAUNCHER_MODULE_DIR/runtime_environment_conda.sh"
soai_managed_runtime__environment_packages_are_current "$2" "$SOAI_MANAGED_RUNTIME_PYTHON_VERSION" 0
"""


def linux_runtime_packages_are_current(source_root: str, *, runtime_path: str) -> bool:
    if not is_linux():
        return False
    environment = dict(os.environ)
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    result = run_argv_capture(
        [
            "bash",
            "-c",
            _INSPECTION_SCRIPT,
            "soai-runtime-inspection",
            os.path.join(
                os.path.abspath(source_root), "backend", "core", "bootstrap", "launcher_posix"
            ),
            os.path.abspath(runtime_path),
        ],
        env=environment,
        timeout=INTERACTIVE_TIMEOUT_SEC,
        encoding="utf-8",
        errors="replace",
    )
    return not result.timed_out and result.return_code == 0
