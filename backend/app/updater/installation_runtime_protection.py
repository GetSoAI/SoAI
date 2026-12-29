"""SoAI - Runtime mutation authority during protected updates [backend/app/updater/installation_runtime_protection.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
import sys
from enum import StrEnum

from app.installation_transaction_admission import list_update_transaction_storage
from app.updater.software_update.install_transaction_inventory import require_rollback_inventory
from app.updater.software_update.install_transaction_state import (
    OLD_COMPLETE_MARKER,
    ROLLBACK_COMPLETE_MARKER,
    ROLLBACK_REQUIRED_MARKER,
    SUCCESS_COMPLETE_MARKER,
    paths_from_transaction_directory,
    validate_transaction_markers,
)
from core.bootstrap.install_diagnostics import InstallDiagnostics
from core.bootstrap.linux_runtime_inspection import linux_runtime_packages_are_current
from core.bootstrap.python_dependencies import (
    bootstrap_python_dependencies_if_needed,
    runtime_dependencies_need_install,
)
from core.bootstrap.venv_paths import get_venv_path
from core.errors.exceptions import StateError
from core.files.path_policy import is_path_inside_directory, is_same_path
from core.filesystem.path_coercion import normalize_filesystem_path

__all__ = (
    "RuntimeMutationScope",
    "inspect_installation_runtime_protection",
    "plan_installation_runtime_directories",
    "prepare_installation_python_dependencies",
)


class RuntimeMutationScope(StrEnum):
    FULL = "full"
    CERTIFICATES = "certificates"
    NONE = "none"


def plan_installation_runtime_directories(
    source_root: str, *, runtime_path: str, edition: str
) -> tuple[str, ...]:
    if (
        edition == "soai-core"
        and linux_runtime_packages_are_current(source_root, runtime_path=runtime_path)
        and not runtime_dependencies_need_install(source_root, runtime_path=runtime_path)
    ):
        return (os.path.join(runtime_path, "ssl"),)
    return (runtime_path,)


def inspect_installation_runtime_protection(base_path: str) -> RuntimeMutationScope:
    scope, _protected_runtime = _read_runtime_protection(base_path)
    return scope


def _read_runtime_protection(base_path: str) -> tuple[RuntimeMutationScope, str | None]:
    transactions = list_update_transaction_storage(base_path)
    if not transactions:
        return RuntimeMutationScope.FULL, None
    paths = paths_from_transaction_directory(base_path, transactions[0])
    validate_transaction_markers(paths.transaction_path)
    if any(
        os.path.isfile(os.path.join(paths.transaction_path, marker))
        for marker in (SUCCESS_COMPLETE_MARKER, ROLLBACK_COMPLETE_MARKER)
    ):
        return RuntimeMutationScope.FULL, None
    if not all(
        os.path.isfile(os.path.join(paths.transaction_path, marker))
        for marker in (OLD_COMPLETE_MARKER, ROLLBACK_REQUIRED_MARKER)
    ):
        raise StateError(
            "Update runtime protection is incomplete. Complete or recover the update before preparing its runtime."
        )
    inventory = require_rollback_inventory(paths, old_complete=True, verify_content=False)
    if inventory is None:
        raise StateError("Update runtime preparation requires its protected rollback inventory.")
    runtime = os.path.realpath(get_venv_path(base_path))
    normalized_runtime = normalize_filesystem_path(runtime)
    if inventory.runtime_directory is not None:
        if not is_same_path(
            normalize_filesystem_path(os.path.realpath(inventory.runtime_directory)),
            normalized_runtime,
        ):
            raise StateError(
                "Restore the prior configured managed-runtime path before preparing this update."
            )
        return RuntimeMutationScope.FULL, runtime
    certificates = os.path.join(normalized_runtime, "ssl")
    if any(
        is_path_inside_directory(
            normalize_filesystem_path(os.path.realpath(directory)), certificates
        )
        for directory in inventory.persisted_state.directory_destinations
    ):
        return RuntimeMutationScope.CERTIFICATES, None
    return RuntimeMutationScope.NONE, None


def prepare_installation_python_dependencies(
    repo_root_path: str,
    *,
    python_executable: str | None = None,
    offline_mode: bool | None = None,
    diagnostics: InstallDiagnostics | None = None,
    verify_environment: bool = False,
) -> bool:
    scope, protected_runtime = _read_runtime_protection(repo_root_path)
    if scope is not RuntimeMutationScope.FULL:
        sys.dont_write_bytecode = True
        os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    return bootstrap_python_dependencies_if_needed(
        repo_root_path,
        python_executable=python_executable,
        offline_mode=offline_mode,
        diagnostics=diagnostics,
        environment_is_mutable=scope is RuntimeMutationScope.FULL,
        protected_runtime=protected_runtime,
        verify_environment=verify_environment,
    )
