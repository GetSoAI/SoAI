"""SoAI - Protected native installation upgrade preparation [backend/app/updater/installation_upgrade_preparation.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os

from app.cli.offline_mode import resolve_config_path
from app.config.io import ConfigIO, ConfigIODependencies
from app.updater.clone_package_upgrade import finalize_clone_package_publications
from app.updater.installation_upgrade_state import (
    plan_installation_update_state,
    require_native_installation_rollback_coverage,
)
from app.updater.plugin_backend_limit_upgrade_ownership import guard_plugin_upgrade_ownership
from app.updater.software_update.activation_state import (
    find_pending_update_activation,
    read_update_activation_identity,
    record_update_activation_identity,
)
from app.updater.software_update.install_transaction_inventory import (
    plan_replacement_roots,
    require_rollback_inventory,
)
from app.updater.software_update.install_transaction_managed_data import (
    validate_managed_data_source,
)
from app.updater.software_update.install_transaction_preparation import prepare_update_rollback
from app.updater.software_update.install_transaction_recovery import (
    recover_unarmed_update_transaction,
)
from app.updater.software_update.install_transaction_state import (
    ROLLBACK_REQUIRED_MARKER,
    UpdateTransactionPaths,
    allocate_update_transaction,
    write_marker,
)
from app.updater.software_update.plugin_reconciliation import (
    plan_plugin_reconciliation,
    reconcile_staged_plugins,
)
from app.updater.windows_installer_preparation import (
    PreparedWindowsInstaller,
    retain_windows_recovery_runtime,
    verify_windows_installer_original_backup,
)
from core.bootstrap.disk_reservation_provider import create_bootstrap_disk_reservation_provider
from core.bootstrap.install_locks import inherited_install_lock_is_valid
from core.bootstrap.install_payload import managed_root_entries
from core.config.runtime_config import Config
from core.config.value_validation import is_config_dict
from core.errors.exceptions import StateError
from core.filesystem.open_files import read_regular_file_no_symlink
from core.logging.protocols import LoggerProtocol
from core.meta.paths import join_data_abs
from core.meta.software_upgrade_support import require_software_upgrade_baseline
from core.tasks.software_update_result import (
    create_software_update_task_id,
)

__all__ = ("prepare_owned_installation_upgrade", "require_installation_upgrade_support")


def require_installation_upgrade_support(
    base_path: str,
    *,
    edition: str,
    target_version: str,
    original_root: str | None = None,
) -> None:
    pending = find_pending_update_activation(base_path, include_preparation=True)
    if pending is not None:
        if pending.edition != edition:
            raise StateError("Installer admission conflicts with the protected update edition.")
        source_version = pending.from_version
    else:
        source_version = (
            read_regular_file_no_symlink(
                os.path.join(original_root or base_path, "VERSION"), max_bytes=128
            )
            .decode("utf-8")
            .strip()
        )
    require_software_upgrade_baseline(source_version, target_version)


def prepare_owned_installation_upgrade(
    *,
    base_path: str,
    source: str,
    staged: str,
    edition: str,
    original_root: str,
    retained_installation_root: str | None,
    native_backup_root: str | None,
    allocated: list[UpdateTransactionPaths],
    logger: LoggerProtocol,
    native_inventory: PreparedWindowsInstaller | None = None,
) -> None:
    with guard_plugin_upgrade_ownership(base_path, edition=edition, logger=logger):
        provider = create_bootstrap_disk_reservation_provider(base_path)
        installed_plugins = os.path.join(original_root, "plugins")
        target_version = (
            read_regular_file_no_symlink(os.path.join(source, "VERSION"), max_bytes=128)
            .decode("utf-8")
            .strip()
        )
        require_installation_upgrade_support(
            base_path,
            edition=edition,
            target_version=target_version,
            original_root=original_root,
        )
        prepared = find_pending_update_activation(base_path, include_preparation=True)
        if prepared is not None and not os.path.isfile(
            os.path.join(prepared.paths.transaction_path, ROLLBACK_REQUIRED_MARKER)
        ):
            recover_unarmed_update_transaction(
                prepared.paths,
                logger,
                cause=StateError("Installer preparation was interrupted."),
                retained_installation_root=retained_installation_root,
                installation_lock_held=True,
            )
            prepared = None
        source_version = (
            prepared.from_version
            if prepared is not None
            else read_regular_file_no_symlink(os.path.join(original_root, "VERSION"), max_bytes=128)
            .decode("utf-8")
            .strip()
        )
        if prepared is None:
            validate_managed_data_source(source)
            config_path = resolve_config_path(base_path)
            config_source = (
                config_path
                if os.path.lexists(config_path)
                else join_data_abs(source, "config", "config.default.yaml")
            )
            io_owner = ConfigIO(
                ConfigIODependencies(
                    base_path=base_path,
                    core_config_path=config_path,
                    plugins_path=None,
                    lock_directory=None,
                    logger=logger,
                )
            )
            payload = io_owner.parse_config_contents(
                read_regular_file_no_symlink(config_source).decode("utf-8"),
                config_name="config",
                config_path=config_source,
            )
            if not is_config_dict(payload):
                raise StateError("Installer configuration contains unsupported values.")
            config = Config(payload, main_app_base_dir=base_path)
            paths = allocate_update_transaction(
                base_path,
                installation_lock_held=True,
                inherited_install_lock_validator=inherited_install_lock_is_valid,
            )
            allocated.append(paths)
            record_update_activation_identity(
                paths,
                task_id=create_software_update_task_id(),
                edition=edition,
                from_version=source_version,
                to_version=target_version,
                config_path=config_path,
            )
            roots = tuple(
                entry
                for entry in managed_root_entries(edition)
                if os.path.lexists(os.path.join(staged, entry))
                or os.path.lexists(os.path.join(original_root, entry))
            )
            state = plan_installation_update_state(
                base_path=base_path,
                source_root=source,
                edition=edition,
                replacement_roots=roots,
                config=config,
                config_path=config_path,
                native_inventory=native_inventory,
            )
            if retained_installation_root is None and native_backup_root is None:
                directories: tuple[str, ...] = (installed_plugins,)
                if state.external_plugins_path is not None:
                    directories = (installed_plugins, state.external_plugins_path)
                finalize_clone_package_publications(
                    config.get_str("DATA.DATABASE.PATHS.SYSTEM_DB"), directories
                )
            prepare_update_rollback(
                paths,
                identity=read_update_activation_identity(paths),
                state_files=state.state_files,
                state_directories=state.state_directories,
                replacement_roots=plan_replacement_roots(paths, edition, roots),
                retained_installation_root=retained_installation_root,
            )
            if os.name == "nt":
                retain_windows_recovery_runtime(paths, provider, candidate_root=source)
            if native_backup_root is not None:
                verify_windows_installer_original_backup(paths, native_backup_root)
            write_marker(paths.transaction_path, ROLLBACK_REQUIRED_MARKER)
        else:
            if prepared.edition != edition or prepared.to_version != target_version:
                raise StateError("Installer upgrade conflicts with the protected update identity.")
            if native_inventory is not None:
                inventory = require_rollback_inventory(
                    prepared.paths, old_complete=True, verify_content=False
                )
                if inventory is None:
                    raise StateError("Native installation requires its protected update inventory.")
                require_native_installation_rollback_coverage(
                    prepared.paths, inventory, native_inventory
                )
            elif os.name != "nt" and native_backup_root is None:
                inventory = require_rollback_inventory(prepared.paths, old_complete=True)
                if inventory is None or "plugins" not in inventory.replacement_roots:
                    raise StateError("Installer retry requires its verified original snapshot.")
                installed_plugins = os.path.join(prepared.paths.rollback_old_path, "plugins")
        if native_inventory is not None or native_backup_root is not None:
            plan_plugin_reconciliation(
                installed_plugins=installed_plugins,
                staged_plugins=os.path.join(staged, "plugins"),
                source_version=source_version,
                target_version=target_version,
            )
        else:
            reconcile_staged_plugins(
                installed_plugins=installed_plugins,
                staged_plugins=os.path.join(staged, "plugins"),
                source_version=source_version,
                target_version=target_version,
                reservation_provider=provider,
                existing_installation=os.name == "nt" or os.path.lexists(installed_plugins),
                preserve_configurations=os.path.normcase(staged) != os.path.normcase(base_path),
            )
