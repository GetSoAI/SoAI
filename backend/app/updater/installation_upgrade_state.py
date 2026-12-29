"""SoAI - Shared installation rollback state planning [backend/app/updater/installation_upgrade_state.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import TYPE_CHECKING

from app.updater.installation_runtime_protection import plan_installation_runtime_directories
from app.updater.software_update.install_transaction_persisted_state import (
    resolve_update_plugins_path,
    resolve_update_state_files,
)
from app.updater.software_update.install_transaction_state import (
    MANAGED_CONFIG_DEFAULT_RELATIVE_COMPONENTS,
    MANAGED_INSTALL_METADATA_RELATIVE_COMPONENTS,
    MANAGED_VENDOR_RELATIVE_COMPONENTS,
)
from core.bootstrap.runtime_artifacts import runtime_artifact_preservation_directories
from core.bootstrap.venv_paths import get_venv_path
from core.errors.exceptions import StateError
from core.files.path_policy import is_path_inside_directory
from core.platform.os import is_windows

if TYPE_CHECKING:
    from app.updater.software_update.install_transaction_inventory import UpdateRollbackInventory
    from app.updater.software_update.install_transaction_state import UpdateTransactionPaths
    from app.updater.windows_installer_preparation import PreparedWindowsInstaller
    from core.config.protocols import ConfigProtocol

__all__ = (
    "InstallationUpdateState",
    "plan_installation_update_state",
    "require_native_installation_rollback_coverage",
)


@dataclass(frozen=True, slots=True)
class InstallationUpdateState:
    state_files: tuple[str, ...]
    state_directories: tuple[str, ...]
    payload_paths: tuple[str, ...]
    external_plugins_path: str | None


def plan_installation_update_state(
    *,
    base_path: str,
    source_root: str,
    edition: str,
    replacement_roots: tuple[str, ...],
    config: ConfigProtocol | None = None,
    config_path: str,
    native_inventory: PreparedWindowsInstaller | None = None,
    runtime_path: str | None = None,
    plugins_path: str | None = None,
    state_files: tuple[str, ...] = (),
    state_directories: tuple[str, ...] = (),
) -> InstallationUpdateState:
    covered = tuple(
        os.path.realpath(path)
        for path in (
            *(os.path.join(base_path, name) for name in replacement_roots),
            *(
                os.path.join(base_path, *components)
                for components in (
                    MANAGED_VENDOR_RELATIVE_COMPONENTS,
                    MANAGED_CONFIG_DEFAULT_RELATIVE_COMPONENTS,
                    MANAGED_INSTALL_METADATA_RELATIVE_COMPONENTS,
                )
            ),
        )
    )
    native_files = (
        tuple(
            path
            for path in native_inventory.state_files
            if not any(is_path_inside_directory(root, path) for root in covered)
        )
        if native_inventory is not None
        else ()
    )
    native_directories = (
        tuple(
            path
            for path in native_inventory.state_directories
            if not any(is_path_inside_directory(root, path) for root in covered)
        )
        if native_inventory is not None
        else ()
    )
    if config is not None:
        state_files = (*state_files, *resolve_update_state_files(config, config_path))
        if runtime_path is None:
            runtime_path = get_venv_path(base_path)
        if plugins_path is None:
            plugins_path = resolve_update_plugins_path(config)
    runtime_directories = (
        plan_installation_runtime_directories(
            source_root, runtime_path=runtime_path, edition=edition
        )
        if runtime_path is not None
        else ()
    )
    external_plugins = (
        plugins_path
        if plugins_path is not None
        and os.path.normcase(plugins_path) != os.path.normcase(os.path.join(base_path, "plugins"))
        else None
    )
    return InstallationUpdateState(
        state_files=(*state_files, *native_files),
        state_directories=(
            *state_directories,
            *native_directories,
            *runtime_directories,
            *(runtime_artifact_preservation_directories(base_path) if is_windows() else ()),
            *((external_plugins,) if external_plugins is not None else ()),
        ),
        payload_paths=covered,
        external_plugins_path=external_plugins,
    )


def require_native_installation_rollback_coverage(
    paths: UpdateTransactionPaths,
    inventory: UpdateRollbackInventory,
    native_inventory: PreparedWindowsInstaller,
) -> None:
    protected_directories = tuple(
        os.path.realpath(path)
        for path in (
            *(os.path.join(paths.base_path, name) for name in inventory.replacement_roots),
            os.path.join(paths.base_path, *MANAGED_VENDOR_RELATIVE_COMPONENTS),
            *inventory.persisted_state.directory_destinations,
        )
    )
    protected_files = {
        os.path.normcase(os.path.realpath(path))
        for path in (
            *inventory.persisted_state.destinations.values(),
            os.path.join(paths.base_path, *MANAGED_CONFIG_DEFAULT_RELATIVE_COMPONENTS),
            os.path.join(paths.base_path, *MANAGED_INSTALL_METADATA_RELATIVE_COMPONENTS),
        )
    }
    for path in (*native_inventory.state_files, *native_inventory.state_directories):
        if any(is_path_inside_directory(directory, path) for directory in protected_directories):
            continue
        if path in native_inventory.state_files and os.path.normcase(path) in protected_files:
            continue
        raise StateError(
            "Native installation replacement is outside its protected update inventory."
        )
