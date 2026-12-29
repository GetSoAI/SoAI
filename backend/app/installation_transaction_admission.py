"""SoAI - Exclusive admission of installation state changes [backend/app/installation_transaction_admission.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
import sys
from collections.abc import Callable, Generator, Sequence
from contextlib import contextmanager
from typing import TYPE_CHECKING

from core.bootstrap.install_locks import inherited_install_lock_is_valid
from core.bootstrap.launcher_config import is_fresh_core_archive_initialization
from core.bootstrap.lock import (
    INSTALLATION_TRANSACTION_LOCK_FILENAME,
    acquire_interprocess_lock,
    require_no_foreign_install_lock,
)
from core.errors.exceptions import ConflictError, StateError
from core.filesystem.path_coercion import normalize_filesystem_path
from core.meta.paths import join_data_abs
from core.security.public_text_redaction import redact_public_text_fragments
from core.system.commands import run_argv_capture
from core.timing.constants import CONTROL_TIMEOUT_SEC, EXTENDED_TIMEOUT_SEC

if TYPE_CHECKING:
    from core.bootstrap.install_diagnostics import InstallDiagnostics

__all__ = (
    "INSTALLATION_TRANSACTION_LOCK_FILENAME",
    "RESTORE_JOURNAL_RELATIVE_PATH",
    "TRANSACTION_CLEANUP_PREFIX",
    "TRANSACTION_PREFIX",
    "guard_installation_transaction_admission",
    "list_update_transaction_storage",
    "prepare_fresh_core_archive_database",
    "reject_unfinished_installation_transactions",
)

TRANSACTION_PREFIX = ".soai_update_transaction_"
TRANSACTION_CLEANUP_PREFIX = ".soai_update_cleanup_"
RESTORE_JOURNAL_RELATIVE_PATH = ("state", "backup_restore_journal.json")


@contextmanager
def guard_installation_transaction_admission(
    project_root: str,
    *,
    installation_lock_held: bool = False,
    inherited_install_lock_validator: Callable[[str], bool] | None = None,
) -> Generator[None]:
    require_no_foreign_install_lock(
        project_root, inherited_install_lock_validator=inherited_install_lock_validator
    )
    if installation_lock_held:
        reject_unfinished_installation_transactions(project_root)
        yield
        return
    with acquire_interprocess_lock(
        join_data_abs(project_root, "locks", INSTALLATION_TRANSACTION_LOCK_FILENAME),
        timeout_sec=CONTROL_TIMEOUT_SEC,
    ):
        require_no_foreign_install_lock(
            project_root, inherited_install_lock_validator=inherited_install_lock_validator
        )
        reject_unfinished_installation_transactions(project_root)
        yield


def prepare_fresh_core_archive_database(
    project_root: str, arguments: Sequence[str], *, diagnostics: InstallDiagnostics | None = None
) -> None:
    if not is_fresh_core_archive_initialization(project_root, arguments):
        return
    with guard_installation_transaction_admission(
        project_root, inherited_install_lock_validator=inherited_install_lock_is_valid
    ):
        result = run_argv_capture(
            [
                sys.executable,
                "-P",
                "-c",
                """import sys
from database.fresh_database import create_fresh_core_archive_database
create_fresh_core_archive_database(sys.argv[1], sys.argv[2:])
""",
                project_root,
                *arguments,
            ],
            cwd=project_root,
            env={**os.environ, "PYTHONPATH": os.path.join(project_root, "backend")},
            timeout=EXTENDED_TIMEOUT_SEC,
            encoding="utf-8",
            errors="replace",
        )
        if diagnostics is not None:
            diagnostics.record_command_result("Initialize fresh archive database", result)
        if result.return_code != 0:
            stderr = result.stderr.strip()
            diagnostic = redact_public_text_fragments(stderr.splitlines()[-1]) if stderr else ""
            raise StateError(
                f"Could not initialize the fresh archive database (exit {result.return_code}). {diagnostic}"
            )


def list_update_transaction_storage(project_root: str) -> tuple[str, ...]:
    names = tuple(
        sorted(
            name
            for name in os.listdir(project_root)
            if name.startswith((TRANSACTION_PREFIX, TRANSACTION_CLEANUP_PREFIX))
        )
    )
    if len(names) > 1:
        raise StateError("Multiple update transactions conflict; preserve all evidence for repair.")
    paths = tuple(os.path.join(project_root, name) for name in names)
    if any(os.path.islink(path) or not os.path.isdir(path) for path in paths):
        raise StateError("Update transaction storage is invalid; preserve it for repair.")
    return paths


def reject_unfinished_installation_transactions(project_root: str) -> None:
    if os.path.lexists(
        normalize_filesystem_path(join_data_abs(project_root, *RESTORE_JOURNAL_RELATIVE_PATH))
    ):
        raise ConflictError("An unfinished backup restore transaction already exists.")
    if any(
        name.startswith((TRANSACTION_PREFIX, TRANSACTION_CLEANUP_PREFIX))
        for name in os.listdir(normalize_filesystem_path(project_root))
    ):
        raise ConflictError(
            "A software update awaits activation or recovery. Complete it before starting another update or backup restore."
        )
