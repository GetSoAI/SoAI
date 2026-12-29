"""SoAI - Target update runtime dependency and migration-hook preparation [backend/app/updater/target_runtime_preparation.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
from subprocess import CalledProcessError

from app.cli.offline_mode import resolve_config_path
from app.edition_composition import UpdaterComposition
from app.updater.installation_runtime_protection import prepare_installation_python_dependencies
from app.updater.plugin_backend_limit_upgrade_ownership import guard_plugin_upgrade_ownership
from app.updater.post_update_hook import main
from app.updater.software_update.activation_state import (
    find_pending_update_activation,
    require_armed_update_transaction,
)
from app.updater.software_update.install_transaction_inventory import require_rollback_inventory
from app.updater.software_update.update_lock import resolve_software_update_lock_dir
from core.bootstrap.backend_bytecode import compile_backend_bytecode
from core.bootstrap.install_locks import inherited_install_lock_is_valid
from core.bootstrap.venv_paths import get_venv_path, get_venv_python_executable
from core.config.numeric import coerce_int_or_none
from core.config.protocols import ConfigProtocol
from core.errors.exception_logging import log_exception, log_handled_exception
from core.errors.exceptions import StateError, ValidationError
from core.errors.recoverable_exceptions import RECOVERABLE_EXCEPTIONS
from core.logging.protocols import LoggerProtocol
from core.logging.trace import get_logger
from core.meta.paths import join_data_abs
from core.meta.version import __version__
from core.system.commands import run_argv_capture
from core.tasks.type_catalog import build_base_task_catalog

__all__ = (
    "prepare_target_update_runtime",
    "prepare_windows_installation_migrations",
    "run_target_update_migrations",
)

OPERATION_APPLICATION_UPDATER_POST_UPDATE_HOOK = "application_updater.post_update_hook"
LOGGER_NAME = "SoAI.app.updater.target_runtime_preparation"
OPERATION_PREPARE_DEPENDENCIES = "application_updater.prepare_dependencies"
DEPENDENCY_PREPARATION_EXCEPTIONS: tuple[type[Exception], ...] = (
    OSError,
    CalledProcessError,
    StateError,
    ValidationError,
    *RECOVERABLE_EXCEPTIONS,
)


def prepare_target_update_runtime(
    *,
    base_path: str,
    config_path: str,
    config: ConfigProtocol,
    updater: UpdaterComposition,
    logger: LoggerProtocol,
) -> bool:
    runtime_python = get_venv_python_executable(get_venv_path(base_path))
    try:
        prepare_installation_python_dependencies(
            base_path,
            python_executable=runtime_python,
            offline_mode=config.get_bool("SYSTEM.RUNTIME.STAY_OFFLINE"),
        )
    except DEPENDENCY_PREPARATION_EXCEPTIONS as exception:
        log_handled_exception(
            logger,
            exception,
            message="Target dependency preparation failed.",
            operation=OPERATION_PREPARE_DEPENDENCIES,
            level="error",
        )
        return False
    try:
        compile_backend_bytecode(base_path)
    except DEPENDENCY_PREPARATION_EXCEPTIONS as exception:
        log_handled_exception(
            logger,
            exception,
            message="Target backend bytecode preparation failed; SoAI compiles on demand.",
            operation=OPERATION_PREPARE_DEPENDENCIES,
            level="warning",
        )
    return run_target_update_migrations(
        base_path=base_path,
        config_path=config_path,
        config=config,
        updater=updater,
        logger=logger,
    )


def run_target_update_migrations(
    *,
    base_path: str,
    config_path: str,
    config: ConfigProtocol,
    updater: UpdaterComposition,
    logger: LoggerProtocol,
) -> bool:
    runtime_python = get_venv_python_executable(get_venv_path(base_path))
    hook_module = updater.post_update_hook_module
    hook_script = os.path.join(
        base_path,
        updater.post_update_hook_relative_path,
    )
    if os.path.exists(hook_script):
        logger.info("Executing post-update hook script...")
        hook_timeout = _resolve_post_update_hook_timeout_seconds(config, logger=logger)
        if hook_timeout is None:
            return False
        try:
            pythonpath = os.pathsep.join((os.path.join(base_path, "backend"), base_path))
            env = dict(os.environ)
            env["SOAI_CONFIG_PATH"] = config_path
            existing_pythonpath = env.get("PYTHONPATH")
            env["PYTHONPATH"] = (
                f"{pythonpath}{os.pathsep}{existing_pythonpath}"
                if existing_pythonpath
                else pythonpath
            )
            hook_argv = [runtime_python, "-B", "-P", "-m", hook_module]
            result = run_argv_capture(hook_argv, cwd=base_path, timeout=hook_timeout, env=env)
            if result.timed_out:
                logger.error(
                    "Post-update hook stopped at the configured %s limit of %d seconds.",
                    "SYSTEM.UPDATER.POST_UPDATE_HOOK_TIMEOUT_SEC",
                    hook_timeout,
                )
            if result.timed_out or result.return_code != 0:
                raise CalledProcessError(
                    result.return_code, hook_argv, output=result.stdout, stderr=result.stderr
                )
            logger.info("Post-update hook finished successfully:\n%s", result.stdout)
        except CalledProcessError as exception:
            log_handled_exception(
                logger,
                exception,
                message="Post-update hook failed.",
                operation=OPERATION_APPLICATION_UPDATER_POST_UPDATE_HOOK,
                details={
                    "returncode": exception.returncode,
                    "stdout": str(exception.output or "").strip(),
                    "stderr": str(exception.stderr or "").strip(),
                },
                level="error",
            )
            return False
        except RECOVERABLE_EXCEPTIONS as exception:
            log_exception(
                logger,
                exception,
                message="Post-update hook failed.",
                operation=OPERATION_APPLICATION_UPDATER_POST_UPDATE_HOOK,
                level="error",
            )
            return False
    return True


def _resolve_post_update_hook_timeout_seconds(
    config: ConfigProtocol,
    *,
    logger: LoggerProtocol,
) -> int | None:
    raw = config.get("SYSTEM.UPDATER.POST_UPDATE_HOOK_TIMEOUT_SEC", 7200)
    if raw is None:
        return 7200
    return coerce_int_or_none(
        raw,
        minimum=1,
        invalid_message="SYSTEM.UPDATER.POST_UPDATE_HOOK_TIMEOUT_SEC must be a positive integer.",
        below_minimum_message="SYSTEM.UPDATER.POST_UPDATE_HOOK_TIMEOUT_SEC must be greater than 0.",
        logger=logger,
    )


def prepare_windows_installation_migrations() -> int:
    base_path = os.path.abspath(os.getcwd())
    install_lock = join_data_abs(base_path, "state", "locks", "soai.install.lock.d")
    if not inherited_install_lock_is_valid(install_lock):
        raise StateError("Windows migration preparation requires verified installation ownership.")
    with guard_plugin_upgrade_ownership(
        base_path,
        edition="soai-core",
        logger=get_logger(LOGGER_NAME),
    ):
        if os.path.lexists(resolve_software_update_lock_dir(base_path)):
            pending = find_pending_update_activation(base_path, include_preparation=True)
            if (
                pending is None
                or pending.edition != "soai-core"
                or pending.to_version != __version__
                or os.path.normcase(pending.config_path)
                != os.path.normcase(resolve_config_path(base_path))
            ):
                raise StateError(
                    "Installer migration preparation conflicts with its protected update identity."
                )
            require_armed_update_transaction(pending.paths)
            if require_rollback_inventory(pending.paths, old_complete=True) is None:
                raise StateError(
                    "Installer migration preparation lacks its retained rollback inventory."
                )
            return 0
    return main(build_base_task_catalog())


if __name__ == "__main__":
    raise SystemExit(prepare_windows_installation_migrations())
