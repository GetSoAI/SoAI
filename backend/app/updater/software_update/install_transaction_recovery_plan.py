"""SoAI - Read-only update recovery decisions [backend/app/updater/software_update/install_transaction_recovery_plan.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
from enum import Enum

from app.backup.restore_journal import require_no_pending_restore
from app.installation_transaction_admission import (
    INSTALLATION_TRANSACTION_LOCK_FILENAME,
    TRANSACTION_PREFIX,
    list_update_transaction_storage,
)
from app.updater.software_update.activation_state import (
    activation_commit_lock_path,
    activation_process_path,
    read_pending_update_activation,
    read_update_activation_identity,
    require_armed_update_transaction,
    require_update_candidate_stopped,
    validate_update_recovery_evidence,
)
from app.updater.software_update.install_transaction_inventory import (
    ROLLBACK_INVENTORY_FILENAME,
    require_retained_installation_root,
    require_rollback_inventory,
)
from app.updater.software_update.install_transaction_managed_data import (
    validate_managed_data_destinations,
)
from app.updater.software_update.install_transaction_state import (
    ACTIVATION_FAILED_MARKER,
    OLD_COMPLETE_MARKER,
    PREPARING_MARKER,
    ROLLBACK_COMPLETE_MARKER,
    ROLLBACK_INVENTORY_REQUIRED_MARKER,
    ROLLBACK_REQUIRED_MARKER,
    SUCCESS_COMPLETE_MARKER,
    UpdateTransactionPaths,
    marker_path,
    paths_from_transaction_directory,
)
from app.updater.software_update.update_lock import guarded_software_update_recovery
from core.bootstrap.install_locks import inherited_install_lock_is_valid
from core.bootstrap.lock import acquire_interprocess_lock, require_no_foreign_install_lock
from core.errors.exceptions import StateError
from core.meta.paths import join_data_abs
from core.timing.constants import CONTROL_TIMEOUT_SEC

__all__ = (
    "UpdateRecoveryAction",
    "inspect_update_restorations",
    "plan_transaction_recovery",
    "admit_pending_update_startup",
)


class UpdateRecoveryAction(Enum):
    ACTIVATE = "activate"
    RESTORE = "restore"
    CLEAN_COMMITTED = "clean_committed"
    CLEAN_INTERRUPTED = "clean_interrupted"


def admit_pending_update_startup(base_path: str) -> bool:
    with (
        acquire_interprocess_lock(
            join_data_abs(base_path, "locks", INSTALLATION_TRANSACTION_LOCK_FILENAME),
            timeout_sec=CONTROL_TIMEOUT_SEC,
        ),
        acquire_interprocess_lock(
            activation_commit_lock_path(base_path), timeout_sec=CONTROL_TIMEOUT_SEC
        ),
    ):
        require_no_foreign_install_lock(
            base_path, inherited_install_lock_validator=inherited_install_lock_is_valid
        )
        require_no_pending_restore(base_path)
        storage = list_update_transaction_storage(base_path)
        if not storage or not os.path.basename(storage[0]).startswith(TRANSACTION_PREFIX):
            return False
        paths = paths_from_transaction_directory(base_path, storage[0])
        if (
            plan_transaction_recovery(paths, allow_pending_activation=True)
            is not UpdateRecoveryAction.ACTIVATE
        ):
            return False
        require_armed_update_transaction(paths)
        return True


def plan_transaction_recovery(
    paths: UpdateTransactionPaths,
    *,
    allow_pending_activation: bool,
    retained_installation_root: str | None = None,
) -> UpdateRecoveryAction:
    validate_update_recovery_evidence(paths)
    transaction_path = paths.transaction_path
    if os.path.exists(marker_path(transaction_path, SUCCESS_COMPLETE_MARKER)):
        return UpdateRecoveryAction.CLEAN_COMMITTED
    rollback_complete = os.path.exists(marker_path(transaction_path, ROLLBACK_COMPLETE_MARKER))
    if read_pending_update_activation(paths) is not None:
        if (
            not os.path.lexists(activation_process_path(paths))
            and not rollback_complete
            and not os.path.exists(marker_path(transaction_path, ACTIVATION_FAILED_MARKER))
        ):
            if not allow_pending_activation:
                raise StateError("An installed update awaits explicit startup activation.")
            if require_rollback_inventory(paths, old_complete=True, verify_content=False) is None:
                raise StateError("Pending activation has no required rollback inventory.")
            return UpdateRecoveryAction.ACTIVATE
        require_update_candidate_stopped(paths)
    if rollback_complete:
        return UpdateRecoveryAction.CLEAN_INTERRUPTED
    if os.path.exists(marker_path(transaction_path, ROLLBACK_REQUIRED_MARKER)):
        if not os.path.isdir(paths.rollback_old_path) or os.path.islink(paths.rollback_old_path):
            raise StateError(
                "Update rollback originals are unavailable; preserve the transaction for repair."
            )
        require_rollback_inventory(
            paths,
            old_complete=os.path.exists(marker_path(transaction_path, OLD_COMPLETE_MARKER)),
        )
        validate_managed_data_destinations(paths)
        return UpdateRecoveryAction.RESTORE
    preparation_started = os.path.exists(marker_path(transaction_path, PREPARING_MARKER))
    if (
        not preparation_started
        and os.path.lexists(paths.rollback_old_path)
        and (
            os.path.islink(paths.rollback_old_path)
            or not os.path.isdir(paths.rollback_old_path)
            or os.listdir(paths.rollback_old_path)
        )
    ):
        raise StateError(
            "Unmarked update transaction contains rollback evidence; preserve it for repair."
        )
    if (
        preparation_started
        or os.path.lexists(os.path.join(transaction_path, ROLLBACK_INVENTORY_FILENAME))
        or os.path.lexists(marker_path(transaction_path, ROLLBACK_INVENTORY_REQUIRED_MARKER))
    ):
        if retained_installation_root is not None:
            identity = read_update_activation_identity(paths)
            require_retained_installation_root(
                paths.base_path,
                retained_installation_root,
                edition=identity.edition,
                expected_version=identity.from_version,
            )
        inventory = require_rollback_inventory(
            paths,
            old_complete=False,
            originals_at_installation=True,
            retained_installation_root=retained_installation_root,
        )
        if inventory is None:
            raise StateError("Prepared update is missing its original inventory.")
        return UpdateRecoveryAction.CLEAN_INTERRUPTED
    return UpdateRecoveryAction.CLEAN_INTERRUPTED


def inspect_update_restorations(base_path: str) -> tuple[str, ...]:
    resolved_base_path = os.path.abspath(base_path)
    if not os.path.isdir(resolved_base_path):
        return ()
    restoration_paths: list[str] = []
    with guarded_software_update_recovery(resolved_base_path):
        for transaction_path in list_update_transaction_storage(resolved_base_path):
            name = os.path.basename(transaction_path)
            if not name.startswith(TRANSACTION_PREFIX):
                continue
            if os.path.islink(transaction_path) or not os.path.isdir(transaction_path):
                raise StateError("Update transaction storage is invalid; preserve it for repair.")
            action = plan_transaction_recovery(
                paths_from_transaction_directory(resolved_base_path, transaction_path),
                allow_pending_activation=True,
            )
            if action is UpdateRecoveryAction.RESTORE:
                require_no_pending_restore(resolved_base_path)
                restoration_paths.append(transaction_path)
    return tuple(restoration_paths)
