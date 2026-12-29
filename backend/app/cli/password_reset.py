"""SoAI - Admin password reset CLI utility [backend/app/cli/password_reset.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import logging
import os

from ruamel.yaml import YAML

from app.cli.credential_input import read_confirmed_password
from app.cli.offline_database import close_offline_database
from app.cli.offline_mode import resolve_config_path
from app.cli.process_control import finalize_and_force_exit
from app.composition.build_cancellation_system import build_cancellation_system
from app.config.schema_disk_reconciliation import coerce_config_yaml_mapping
from app.installation_transaction_admission import guard_installation_transaction_admission
from core.config.runtime_config import Config
from core.errors.exception_logging import log_exception
from core.errors.exceptions import DatabaseQuiescenceError, ValidationError
from core.errors.recoverable_exceptions import RECOVERABLE_EXCEPTIONS
from core.filesystem.open_files import open_text
from core.logging.bootstrap import setup_bootstrap_logger
from core.runtime.event_loop_runner import run_coroutine_in_new_event_loop
from core.security.password_hashing import PasswordContext
from core.tasks.type_catalog import TaskTypeCatalog
from core.users.protocols_database import DatabaseUsersProtocol
from core.users.username import require_canonical_username
from database.core.factory import create_database_core
from database.repositories.dependencies import DatabaseRepositoryDependencies
from database.repositories.users.users import DatabaseUsers

__all__ = ("run_password_reset",)

OPERATION_APP_CLI_CREDENTIAL_RESET = "app.cli.password_reset"


def run_password_reset(
    username: str,
    *,
    base_dir: str,
    task_catalog: TaskTypeCatalog,
) -> None:
    logger = setup_bootstrap_logger("SoAI.CLI.PasswordReset", level=logging.INFO)
    cancellation_system = build_cancellation_system(logger=logger)

    async def _async_reset_password(
        database_path: str,
        target_username: str,
        hashed_password: str,
        config: Config,
    ) -> tuple[bool, str | None]:
        canonical_username = require_canonical_username(target_username)
        database_core_instance = await create_database_core(
            config=config,
            database_path=database_path,
            logger=logger,
            cancellation_binder=cancellation_system.binder,
            finalizer_tracker=cancellation_system.finalizer_tracker,
            metrics_recorder=None,
            task_catalog=task_catalog,
        )
        database_users_instance: DatabaseUsersProtocol = DatabaseUsers(
            DatabaseRepositoryDependencies(
                core=database_core_instance,
                config=config,
                fernet=(),
            ),
        )
        try:
            user = await database_users_instance.get_human_user_by_username(canonical_username)
            if user is None:
                return (False, f"User '{target_username}' not found in the database.")
            success = await database_users_instance.update_user_password(
                canonical_username,
                hashed_password,
            )
            if success:
                return (True, None)
            return (
                False,
                f"Failed to update password for user '{target_username}'. No rows affected.",
            )
        finally:
            failures = await close_offline_database(
                database_core_instance,
                finalizer_tracker=cancellation_system.finalizer_tracker,
                logger=logger,
            )
            if failures:
                raise failures[0]

    logger.info("--- SoAI: Admin Password Reset Utility ---")
    try:
        config_path = resolve_config_path(base_dir)
        with open_text(config_path, encoding="utf-8") as file_handle:
            config_data = YAML(typ="safe").load(file_handle)
        config_payload = coerce_config_yaml_mapping(config_data or {}, config_path=config_path)
        config = Config(config_payload, main_app_base_dir=base_dir)
        database_path_str = config.get_str("DATA.DATABASE.PATHS.SYSTEM_DB")
        if database_path_str is None or not database_path_str.strip():
            raise SystemExit("ERROR: DATA.DATABASE.PATHS.SYSTEM_DB is missing from configuration.")
        candidate_db_path = (
            database_path_str
            if os.path.isabs(database_path_str)
            else os.path.join(base_dir, database_path_str)
        )
        database_path = os.path.abspath(candidate_db_path)
        if not os.path.exists(database_path):
            raise SystemExit(
                f"ERROR: Database file not found at the configured path: '{database_path}'.",
            )
    except RECOVERABLE_EXCEPTIONS as exception:
        raise SystemExit(
            f"ERROR: Could not read configuration to find database: {exception}",
        ) from exception
    try:
        new_password = read_confirmed_password()
    except ValidationError as exception:
        raise SystemExit(exception.message) from exception
    if len(new_password) < 8:
        raise SystemExit("Password must be at least 8 characters. Aborting.")
    hashed_password = PasswordContext().hash(new_password)
    try:
        with guard_installation_transaction_admission(base_dir):
            try:
                success, error_message = run_coroutine_in_new_event_loop(
                    _async_reset_password(database_path, username, hashed_password, config),
                )
            except DatabaseQuiescenceError:
                finalize_and_force_exit(1, logger=logger)
        if success:
            logger.info(
                "Successfully reset password for user '%s'. All previous sessions have been invalidated.",
                username,
            )
        else:
            raise SystemExit(f"ERROR: {error_message}")
    except RECOVERABLE_EXCEPTIONS as exception:
        log_exception(
            logger,
            exception,
            message="An error occurred during the database operation.",
            operation=OPERATION_APP_CLI_CREDENTIAL_RESET,
        )
        raise SystemExit(1) from exception
