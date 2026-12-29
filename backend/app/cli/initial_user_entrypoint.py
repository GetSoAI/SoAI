"""SoAI - Core offline initial-user command composition [backend/app/cli/initial_user_entrypoint.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.bootstrap.launch_console import emit, runtime_import_failure_message
from core.tasks.type_catalog import build_base_task_catalog

__all__ = ()


if __name__ == "__main__":
    try:
        from app.cli.initial_user_provisioning import initial_user_provisioning_entrypoint
    except ImportError as exception:
        emit("ERROR", runtime_import_failure_message(exception.name))
        raise SystemExit(1) from exception
    initial_user_provisioning_entrypoint(
        edition="soai-core", task_catalog=build_base_task_catalog()
    )
