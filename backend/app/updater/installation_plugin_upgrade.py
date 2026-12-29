"""SoAI - Installer plugin selection and protected upgrade lifecycle [backend/app/updater/installation_plugin_upgrade.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import argparse
import os
import sys
from typing import TYPE_CHECKING

from app.backup.restore_destinations import ensure_restore_destination_is_safe
from app.cli.instance_control import handle_stop
from app.cli.windows_lifecycle_request import verify_stopped_instance
from app.installation_transaction_admission import guard_installation_transaction_admission
from app.updater.installation_upgrade_preparation import (
    prepare_owned_installation_upgrade,
    require_installation_upgrade_support,
)
from app.updater.plugin_backend_limit_upgrade_ownership import guard_plugin_upgrade_ownership
from app.updater.software_update.activation_state import (
    find_pending_update_activation,
    prepare_update_activation,
    require_armed_update_transaction,
)
from app.updater.software_update.install_transaction import TRANSACTION_COMMIT_EXCEPTIONS
from app.updater.software_update.install_transaction_inventory import (
    require_retained_installation_root,
)
from app.updater.software_update.install_transaction_recovery import (
    UpdateRepairRequiredError,
    recover_unarmed_update_transaction,
    restore_transaction,
)
from app.updater.software_update.install_transaction_state import (
    NEW_COMPLETE_MARKER,
    ROLLBACK_REQUIRED_MARKER,
    AppliedUpdateTransaction,
    UpdateTransactionPaths,
    build_rollback_top_level_ignore_patterns,
    write_marker,
)
from app.updater.software_update.update_lock import (
    guarded_software_update_recovery,
    resolve_software_update_lock_dir,
)
from core.bootstrap.filename_normalization import (
    normalize_installed_filenames,
    normalized_filenames_are_usable,
    validate_filename_destinations,
)
from core.bootstrap.install_locks import inherited_install_lock_is_valid
from core.bootstrap.install_payload import INSTALL_MANIFEST_FILENAME
from core.bootstrap.launch_console import emit
from core.bootstrap.windows_product_registration import synchronize_windows_product_version
from core.errors.exception_logging import log_exception
from core.errors.exceptions import StateError, ValidationError
from core.files.path_policy import is_path_within_base
from core.logging.bootstrap import setup_bootstrap_logger
from core.logging.trace import get_logger
from core.meta.paths import get_repo_root, join_data_abs
from core.platform.os import is_windows
from core.system.commands import run_argv_capture
from core.tasks.software_update_result import (
    write_software_update_result,
)

if TYPE_CHECKING:
    from app.updater.windows_installer_preparation import PreparedWindowsInstaller

__all__ = (
    "prepare_installation_plugin_upgrade",
    "finish_installation_plugin_upgrade",
    "stop_installation_upgrade",
)

LOGGER_NAME = "SoAI.app.updater.installation_plugin_upgrade"
OPERATION_FRESH_INSTALLATION_CLEANUP = "installation_upgrade.fresh_filename_cleanup"


def stop_installation_upgrade(base_path: str, *, edition: str, target_version: str) -> int:
    lock_path = join_data_abs(base_path, "state", "locks", "soai.install.lock.d")
    if not inherited_install_lock_is_valid(lock_path):
        raise StateError("Installer shutdown requires verified installation ownership.")
    require_installation_upgrade_support(base_path, edition=edition, target_version=target_version)
    with guard_installation_transaction_admission(
        base_path, inherited_install_lock_validator=inherited_install_lock_is_valid
    ):
        with guarded_software_update_recovery(base_path, installation_lock_held=True):
            logger = setup_bootstrap_logger("SoAI.Lifecycle")
    status = 0
    if is_windows():
        if is_path_within_base(base_path, sys.executable):
            raise StateError(
                "Run the update from the extracted candidate installer so its runtime can stop the installed application safely."
            )
        candidate = get_repo_root()
        run_argv_capture(
            [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                os.path.join(candidate, "installer-support", "Remove-SoAI.ps1"),
                "-InstallRoot",
                base_path,
                "-Mode",
                "Stop",
                "-ControlLauncherPath",
                os.path.join(candidate, "soai.exe"),
            ],
            check=True,
            timeout=600,
        )
    elif not verify_stopped_instance(base_path, logger, expected_edition=edition):
        status = handle_stop(base_path, logger, expected_edition=edition)
    if not verify_stopped_instance(base_path, logger, expected_edition=edition):
        if status:
            return status
        raise StateError(
            "SoAI shutdown remains incomplete. Inspect its running processes, instance lock and shutdown recovery marker before retrying the update; application files and user data were retained."
        )
    return 0


def prepare_installation_plugin_upgrade(
    *,
    base_path: str,
    source: str,
    staged: str,
    edition: str,
    retained_installation_root: str | None = None,
    native_backup_root: str | None = None,
    native_inventory: PreparedWindowsInstaller | None = None,
) -> None:
    logger = get_logger(LOGGER_NAME)
    if native_backup_root is not None and retained_installation_root is not None:
        raise StateError(
            "Live-source preparation and retained-source recovery are separate operations."
        )
    original_root = retained_installation_root or base_path
    validate_filename_destinations(staged, base_path, previous_root=original_root)
    for directory in (base_path, source, staged, original_root):
        ensure_restore_destination_is_safe(directory)
        if not os.path.isdir(directory):
            raise StateError("Installer upgrade paths must be regular directories.")
    if retained_installation_root is not None:
        require_retained_installation_root(base_path, original_root, edition=edition)
    if not any(
        os.path.isfile(os.path.join(original_root, *components))
        for components in (("backend", "main.py"), (INSTALL_MANIFEST_FILENAME,))
    ):
        return
    allocated: list[UpdateTransactionPaths] = []
    try:
        prepare_owned_installation_upgrade(
            base_path=base_path,
            source=source,
            staged=staged,
            edition=edition,
            original_root=original_root,
            retained_installation_root=retained_installation_root,
            native_backup_root=native_backup_root,
            allocated=allocated,
            logger=logger,
            native_inventory=native_inventory,
        )
    except UpdateRepairRequiredError:
        raise
    except TRANSACTION_COMMIT_EXCEPTIONS as exception:
        if allocated:
            recover_unarmed_update_transaction(
                allocated[0],
                logger,
                cause=exception,
                retained_installation_root=retained_installation_root,
            )
        raise


def finish_installation_plugin_upgrade(
    base_path: str,
    *,
    edition: str,
    success: bool,
    retained_installation_root: str | None = None,
    cleanup_after_recovery: bool = True,
) -> None:
    logger = get_logger(LOGGER_NAME)
    with guard_plugin_upgrade_ownership(base_path, edition=edition, logger=logger):
        if os.path.lexists(resolve_software_update_lock_dir(base_path)):
            return
        pending = find_pending_update_activation(base_path, include_preparation=True)
        if pending is None:
            if success:
                try:
                    normalize_installed_filenames(base_path)
                except OSError as exception:
                    if not normalized_filenames_are_usable(base_path):
                        raise
                    log_exception(
                        logger,
                        exception,
                        message="Installation is usable; filename cleanup remains pending for the next startup.",
                        operation=OPERATION_FRESH_INSTALLATION_CLEANUP,
                        level="warning",
                    )
            return
        if pending.edition != edition:
            raise StateError("Installer completion edition conflicts with its protected state.")
        if success:
            require_armed_update_transaction(pending.paths)
            if pending.edition == "soai-core":
                synchronize_windows_product_version(base_path, product_version=pending.to_version)
            write_marker(pending.paths.transaction_path, NEW_COMPLETE_MARKER)
            prepare_update_activation(
                AppliedUpdateTransaction(base_path, pending.paths.transaction_path)
            )
            write_software_update_result(
                base_path,
                task_id=pending.task_id,
                from_version=pending.from_version,
                to_version=pending.to_version,
                status="installing",
                message=f"Updating to v{pending.to_version}",
            )
        elif not os.path.isfile(
            os.path.join(pending.paths.transaction_path, ROLLBACK_REQUIRED_MARKER)
        ):
            recover_unarmed_update_transaction(
                pending.paths,
                logger,
                cause=StateError("Installer preparation did not complete."),
                retained_installation_root=retained_installation_root,
                cleanup_after_recovery=cleanup_after_recovery,
                installation_lock_held=True,
            )
        elif not restore_transaction(
            paths=pending.paths,
            top_level_ignore_patterns=build_rollback_top_level_ignore_patterns(
                pending.paths.transaction_path
            ),
            logger=logger,
            cleanup_after_recovery=os.name != "nt",
        ):
            raise StateError(
                "Installer state restoration failed; retained originals require repair."
            )


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("operation", choices=("admit", "stop", "prepare", "finish", "abort"))
    parser.add_argument("--base-path", required=True)
    parser.add_argument("--edition", required=True)
    parser.add_argument("--source")
    parser.add_argument("--staged")
    parser.add_argument("--retained-installation-root")
    parser.add_argument("--target-version")
    parsed = parser.parse_args(arguments)
    if parsed.operation == "stop":
        if not parsed.target_version:
            parser.error("stop requires --target-version")
        return stop_installation_upgrade(
            os.path.abspath(parsed.base_path),
            edition=parsed.edition,
            target_version=parsed.target_version,
        )
    if parsed.operation == "admit":
        if not parsed.target_version:
            parser.error("admit requires --target-version")
        try:
            require_installation_upgrade_support(
                os.path.abspath(parsed.base_path),
                edition=parsed.edition,
                target_version=parsed.target_version,
            )
        except ValidationError as exception:
            emit("ERROR", exception.public_message or str(exception))
            return 2
        except PermissionError:
            emit(
                "ERROR",
                "Permission denied reading installed version or update metadata. Correct its access controls before retrying; keep the existing installation and its data.",
            )
            return 2
        except FileNotFoundError:
            emit(
                "ERROR",
                "Required installed version or update metadata is missing. Repair the existing installation before retrying; keep its data.",
            )
            return 2
        except (OSError, UnicodeError, StateError):
            emit(
                "ERROR",
                "Installed version or update metadata could not be verified. Repair the existing installation and its unfinished update before retrying; keep its data.",
            )
            return 2
        return 0
    if parsed.operation == "prepare":
        if not parsed.source or not parsed.staged:
            parser.error("prepare requires --source and --staged")
        prepare_installation_plugin_upgrade(
            base_path=os.path.abspath(parsed.base_path),
            source=os.path.abspath(parsed.source),
            staged=os.path.abspath(parsed.staged),
            edition=parsed.edition,
            retained_installation_root=parsed.retained_installation_root,
        )
    else:
        finish_installation_plugin_upgrade(
            os.path.abspath(parsed.base_path),
            edition=parsed.edition,
            success=parsed.operation == "finish",
            retained_installation_root=parsed.retained_installation_root,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
