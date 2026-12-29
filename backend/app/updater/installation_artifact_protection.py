"""SoAI - Installer inventory ownership of runtime artifact backups [backend/app/updater/installation_artifact_protection.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
import sys
from dataclasses import dataclass

from app.installation_transaction_admission import list_update_transaction_storage
from app.updater.software_update.activation_state import require_armed_update_transaction
from app.updater.software_update.install_transaction_fingerprint import (
    capture_fingerprint_snapshot,
)
from app.updater.software_update.install_transaction_inventory import require_rollback_inventory
from app.updater.software_update.install_transaction_state import (
    ROLLBACK_COMPLETE_MARKER,
    SUCCESS_COMPLETE_MARKER,
    paths_from_transaction_directory,
    validate_transaction_markers,
)
from core.bootstrap.install_diagnostics import (
    configure_install_cancellation,
    read_install_diagnostics_context,
)
from core.bootstrap.install_locks import inherited_install_lock_is_valid
from core.bootstrap.runtime_artifacts import ensure_runtime_artifacts_if_needed
from core.bootstrap.stage0_environment import require_startup_reservation_owner
from core.errors.exceptions import StateError
from core.files.path_policy import is_path_inside_directory
from core.meta.paths import join_data_abs

__all__ = ("InstallationArtifactBackupPolicy", "installation_artifact_backup_policy")


@dataclass(frozen=True, slots=True)
class InstallationArtifactBackupPolicy:
    protected_directories: tuple[str, ...]
    original_directory_hashes: dict[str, str]

    def retain_backup_for(self, directory: str) -> bool:
        normalized_directory = os.path.realpath(directory)
        if any(
            is_path_inside_directory(root, normalized_directory)
            for root in self.protected_directories
        ):
            return True
        raise StateError(
            "Runtime artifact replacement is outside the protected installation inventory. Repair through the Windows installer before retrying."
        )

    def validate_retained_directory(
        self, retained_directory: str, installation_directory: str
    ) -> None:
        installation_identity = os.path.normcase(os.path.realpath(installation_directory))
        expected_hash = self.original_directory_hashes.get(installation_identity)
        if expected_hash is None:
            raise StateError(
                "The retained runtime generation has no trusted update inventory identity."
            )
        actual_hash = capture_fingerprint_snapshot(retained_directory).aggregate
        if actual_hash != expected_hash:
            raise StateError(
                "The retained runtime generation conflicts with its protected update inventory."
            )


def installation_artifact_backup_policy(
    base_path: str,
) -> InstallationArtifactBackupPolicy | None:
    transactions = list_update_transaction_storage(base_path)
    if not transactions:
        return None
    paths = paths_from_transaction_directory(base_path, transactions[0])
    validate_transaction_markers(paths.transaction_path)
    if any(
        os.path.isfile(os.path.join(paths.transaction_path, marker))
        for marker in (SUCCESS_COMPLETE_MARKER, ROLLBACK_COMPLETE_MARKER)
    ):
        return None
    lock_dir = join_data_abs(base_path, "state", "locks", "soai.install.lock.d")
    if not inherited_install_lock_is_valid(lock_dir):
        require_startup_reservation_owner(base_path)
    require_armed_update_transaction(paths)
    inventory = require_rollback_inventory(paths, old_complete=True, verify_content=False)
    if inventory is None:
        raise StateError("Artifact preparation lacks its protected installation inventory.")
    protected = tuple(
        os.path.realpath(directory)
        for directory in (
            *inventory.persisted_state.directory_destinations,
            *(os.path.join(base_path, root) for root in inventory.replacement_roots),
        )
    )
    original_directory_hashes = {
        os.path.normcase(os.path.realpath(destination)): inventory.original_hashes[entry]
        for entry, destination in inventory.persisted_state.destinations.items()
        if entry in inventory.persisted_state.original_entries
        and destination in inventory.persisted_state.directory_destinations
        and entry in inventory.original_hashes
    }
    return InstallationArtifactBackupPolicy(protected, original_directory_hashes)


if __name__ == "__main__":
    project_root = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.getcwd()
    diagnostics = read_install_diagnostics_context()
    configure_install_cancellation(diagnostics)
    backup_policy = installation_artifact_backup_policy(project_root)
    ensure_runtime_artifacts_if_needed(
        project_root,
        python_executable=sys.executable,
        diagnostics=diagnostics,
        retain_backup_for=(backup_policy.retain_backup_for if backup_policy is not None else None),
        validate_retained_runtime_directory=(
            backup_policy.validate_retained_directory if backup_policy is not None else None
        ),
    )
