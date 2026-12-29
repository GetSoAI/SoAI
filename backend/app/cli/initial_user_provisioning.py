"""SoAI - Foreground offline administrator provisioning [backend/app/cli/initial_user_provisioning.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import errno
import logging
import os
import sqlite3
import sys
from contextlib import ExitStack

from filelock import Timeout

from app.cli.credential_input import read_initial_password
from app.cli.initial_user_admission import guard_initial_user_reservation
from app.cli.initial_user_configuration import (
    prepare_initial_user_configuration,
    require_unchanged_initial_configuration,
)
from app.cli.initial_user_lifetime import InitialUserWriteState, run_initial_user_database_lifetime
from app.cli.instance_lock.file_lock import resolve_instance_lock_path, try_acquire_instance_lock
from app.cli.process_control import (
    ManagementCancellation,
    finalize_and_force_exit,
    guard_management_signals,
)
from app.cli.startup_flags import handle_information_cli_request
from app.cli.windows_console_service import WindowsConsoleService, WindowsConsoleServiceDependencies
from core.bootstrap.provisioning_arguments import (
    PROVISIONING_USAGE_ERROR,
    ProvisioningArguments,
    parse_provisioning_arguments,
)
from core.errors.exceptions import (
    ConflictError,
    DatabaseQuiescenceError,
    SecurityError,
    SoAIError,
    StateError,
    ValidationError,
)
from core.errors.public_projection import project_specific_public_exception
from core.errors.unexpected_exceptions import HANDLED_RUNTIME_EXCEPTIONS
from core.files.file_identity import FileIdentity
from core.filesystem.local_file_trust import retain_trusted_local_path
from core.filesystem.operation_errors import build_filesystem_operation_error
from core.logging.bootstrap import setup_bootstrap_logger
from core.logging.trace import get_logger
from core.meta.paths import get_repo_root
from core.runtime.event_loop_runner import run_coroutine_in_new_event_loop
from core.runtime.process_exit_deadline import ProcessExitDeadline
from core.security.password_hashing import PasswordContext
from core.sqlite.file_permissions import secure_sqlite_file_permissions
from core.tasks.type_catalog import TaskTypeCatalog
from core.timing.constants import (
    BACKGROUND_TIMEOUT_SEC,
    CONTROL_TIMEOUT_SEC,
    EXTENDED_TIMEOUT_SEC,
    LOCAL_IO_TIMEOUT_SEC,
)
from core.users.username import require_canonical_username
from database.core.manager_config import resolve_database_manager_settings
from database.initial_user_outcome import inspect_initial_user_outcome
from database.initial_user_preflight import (
    inspect_initial_user_database,
    require_unchanged_initial_database,
)

LOGGER_NAME = "SoAI.app.cli.initial_user_provisioning"

PROVISIONING_EXCEPTIONS: tuple[type[BaseException], ...] = (
    KeyboardInterrupt,
    asyncio.CancelledError,
    EOFError,
    Timeout,
    sqlite3.Error,
    *HANDLED_RUNTIME_EXCEPTIONS,
)


def _safe_failure_message(exception: BaseException) -> str:
    projection = project_specific_public_exception(exception)
    if projection is not None:
        return projection.message
    if isinstance(exception, KeyboardInterrupt | asyncio.CancelledError):
        return "Provisioning was interrupted. Inspect the reported account outcome before retrying."
    if isinstance(exception, EOFError):
        return (
            "Password input ended before confirmation. Retry using a terminal or --password-stdin."
        )
    if isinstance(exception, SoAIError):
        if isinstance(exception.__cause__, OSError):
            return _safe_failure_message(exception.__cause__)
        return exception.public_message or exception.message
    if isinstance(exception, Timeout):
        return "A configuration lock is busy. Wait for the owning operation and retry."
    if isinstance(exception, sqlite3.Error):
        return "The database could not be inspected or updated safely. Preserve its recovery files and use the installed edition's repair workflow."
    if isinstance(exception, OSError):
        if exception.errno == errno.EROFS:
            return "Storage is read-only. Restore writable local storage before retrying."
        if exception.errno == errno.ENOENT:
            return "A required installed file is missing. Repair the installed edition before retrying."
        return build_filesystem_operation_error(exception).message
    return "Offline provisioning failed. Preserve the installation diagnostics and use the installed edition's repair workflow."


def _failure_exit_code(exception: BaseException) -> int:
    if isinstance(exception, KeyboardInterrupt | asyncio.CancelledError):
        return 130
    if isinstance(exception, ValidationError | EOFError):
        return 2
    if isinstance(exception, ConflictError | Timeout):
        return 3
    if isinstance(exception, StateError | SecurityError | sqlite3.Error):
        return 5
    return 1


def run_initial_user_provisioning(
    invocation: ProvisioningArguments, *, base_dir: str, edition: str, task_catalog: TaskTypeCatalog
) -> int:
    logger = setup_bootstrap_logger(
        LOGGER_NAME, level=logging.DEBUG if invocation.verbose else logging.INFO
    )
    cancellation = ManagementCancellation()
    committed = False
    not_committed = False
    mutation_started = False
    state = InitialUserWriteState()
    database_deadline = ProcessExitDeadline()
    try:
        if invocation.action != "provision" or invocation.username is None:
            raise ValidationError(
                "Use --provision-initial-user USERNAME [--password-stdin] [--verbose]."
            )
        username = require_canonical_username(invocation.username)
        with guard_initial_user_reservation(base_dir, edition=edition, adopt=True):
            with ExitStack() as resources:
                instance_lock_path = resolve_instance_lock_path(base_dir, logger=logger)
                if instance_lock_path is None:
                    raise StateError(
                        "Instance lock location cannot be resolved. Repair the installation before provisioning."
                    )
                retain_trusted_local_path(instance_lock_path, resources)
                os.makedirs(os.path.dirname(instance_lock_path), mode=0o700, exist_ok=True)
                instance_lock = try_acquire_instance_lock(
                    instance_lock_path, logger=logger, raise_on_error=True
                )
                if instance_lock is None:
                    raise ConflictError(
                        "The backend owns this installation. Stop it before provisioning; it has not been terminated."
                    )
                resources.callback(instance_lock.release)
                with ProcessExitDeadline() as preflight_deadline:
                    preflight_deadline.begin_shutdown(EXTENDED_TIMEOUT_SEC)
                    configuration = prepare_initial_user_configuration(
                        base_dir=base_dir, edition=edition, logger=logger, resources=resources
                    )
                    snapshot = inspect_initial_user_database(
                        configuration.database_path, edition=edition, task_catalog=task_catalog
                    )
                windows_console = WindowsConsoleService(
                    WindowsConsoleServiceDependencies(logger=logger)
                )
                with guard_management_signals(cancellation, windows_console=windows_console):
                    with ProcessExitDeadline() as input_deadline:
                        if invocation.password_stdin:
                            input_deadline.begin_shutdown(
                                EXTENDED_TIMEOUT_SEC + CONTROL_TIMEOUT_SEC
                            )
                        sys.stderr.write(
                            "Startup, installation and updates remain excluded until this command exits.\n"
                        )
                        sys.stderr.flush()
                        password = read_initial_password(password_stdin=invocation.password_stdin)
                    with ProcessExitDeadline() as hash_deadline:
                        hash_deadline.begin_shutdown(EXTENDED_TIMEOUT_SEC)
                        hashed_password = PasswordContext().hash(password)
                    del password
                    require_unchanged_initial_configuration(configuration)
                    require_unchanged_initial_database(configuration.database_path, snapshot)
                    settings = resolve_database_manager_settings(
                        configuration.config, logger=logger
                    )
                    hard_timeout = (
                        settings.writer_init_timeout
                        + settings.writer_operation_timeout
                        + 2
                        * max(
                            settings.writer_shutdown_timeout,
                            settings.sqlite_connect_timeout,
                            CONTROL_TIMEOUT_SEC,
                        )
                        + EXTENDED_TIMEOUT_SEC
                        + BACKGROUND_TIMEOUT_SEC
                        + 4 * LOCAL_IO_TIMEOUT_SEC
                    )
                    database_deadline.begin_shutdown(hard_timeout)
                    cancellation.retain_outcome_inspection = True
                    secure_sqlite_file_permissions(configuration.database_path)
                    identity = FileIdentity.from_stat(
                        os.stat(configuration.database_path, follow_symlinks=False)
                    )
                    mutation_started = True
                    try:
                        run_coroutine_in_new_event_loop(
                            run_initial_user_database_lifetime(
                                config=configuration.config,
                                database_path=configuration.database_path,
                                username=username,
                                hashed_password=hashed_password,
                                edition=edition,
                                task_catalog=task_catalog,
                                logger=logger,
                                cancellation=cancellation,
                                state=state,
                            )
                        )
                    except PROVISIONING_EXCEPTIONS as exception:
                        if state.failure is None or isinstance(exception, DatabaseQuiescenceError):
                            state.failure = exception
                    if not state.quiescent or isinstance(state.failure, DatabaseQuiescenceError):
                        try:
                            sys.stderr.write(
                                "Database shutdown could not be proved. Account outcome is unresolved; ownership evidence has been retained. Use the installed edition's recovery workflow.\n"
                            )
                            sys.stderr.flush()
                        finally:
                            finalize_and_force_exit(5, logger=logger)
                    outcome = inspect_initial_user_outcome(
                        configuration.database_path,
                        identity=identity,
                        username=username,
                        hashed_password=hashed_password,
                        edition=edition,
                        task_catalog=task_catalog,
                    )
                    del hashed_password
                    if outcome == "unresolved":
                        raise StateError(
                            "Account outcome is unresolved. Preserve the database and recovery files; use repair before any further mutation."
                        )
                    committed = outcome == "committed"
                    not_committed = outcome == "not_committed"
                    if committed:
                        sys.stdout.write(
                            f"Initial administrator '{username}' exists. Start the installed edition, sign in, complete required licensing in Settings, and perform the requested restart.\n"
                        )
                        sys.stdout.flush()
                        if state.failure is not None or cancellation.interrupted:
                            sys.stderr.write(
                                "The account was committed, but the operation was interrupted or cleanup failed. Do not provision again.\n"
                            )
                            sys.stderr.flush()
                            return 4
                        return 0
                    sys.stderr.write("No account was created. ")
                    failure = state.failure or StateError(
                        "The account transaction did not commit. Inspect diagnostics before retrying."
                    )
                    sys.stderr.write(f"{_safe_failure_message(failure)}\n")
                    sys.stderr.flush()
                    return _failure_exit_code(failure)
    except PROVISIONING_EXCEPTIONS as exception:
        try:
            if committed:
                sys.stderr.write(
                    "The initial administrator exists, but output, cleanup or ownership release failed. Do not provision again.\n"
                )
            elif not_committed:
                sys.stderr.write(
                    "No account was created, but cleanup or ownership release failed.\n"
                )
            elif mutation_started:
                sys.stderr.write(
                    "Account outcome could not be established. Preserve the database and recovery evidence before retrying.\n"
                )
            sys.stderr.write(f"{_safe_failure_message(exception)}\n")
            sys.stderr.flush()
        except OSError:
            finalize_and_force_exit(
                4 if committed else 5 if mutation_started and not not_committed else 1,
                logger=logger,
            )
        if committed:
            return 4
        if mutation_started and not not_committed:
            return 5
        return _failure_exit_code(exception)
    finally:
        try:
            database_deadline.close()
        except PROVISIONING_EXCEPTIONS:
            finalize_and_force_exit(
                4 if committed else 5 if mutation_started and not not_committed else 1,
                logger=logger,
            )
    raise StateError("Initial-user provisioning ended without a terminal outcome.")


def initial_user_provisioning_entrypoint(*, edition: str, task_catalog: TaskTypeCatalog) -> None:
    information_exit = handle_information_cli_request(sys.argv[1:])
    invocation = parse_provisioning_arguments(sys.argv[1:])
    if information_exit is not None:
        exit_code = information_exit
    elif invocation is None or invocation.action != "provision":
        sys.stderr.write(f"{PROVISIONING_USAGE_ERROR}\n")
        exit_code = 2
    else:
        exit_code = run_initial_user_provisioning(
            invocation, base_dir=get_repo_root(), edition=edition, task_catalog=task_catalog
        )
    finalize_and_force_exit(exit_code, logger=get_logger(LOGGER_NAME))


__all__ = ("initial_user_provisioning_entrypoint", "run_initial_user_provisioning")
