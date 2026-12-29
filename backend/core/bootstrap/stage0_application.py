"""SoAI - Shared stage-zero application bootstrap [backend/core/bootstrap/stage0_application.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Callable
from contextlib import ExitStack

from core.bootstrap.install_arguments import (
    contains_install_command_or_option,
    parse_install_arguments,
)
from core.bootstrap.install_deps_flags import contains_install_deps_flag
from core.bootstrap.install_lock_recovery import (
    admit_windows_installation_preparation,
    recover_windows_startup_install_lock,
)
from core.bootstrap.install_locks import (
    release_lock_dir,
)
from core.bootstrap.install_payload import (
    validate_installation_source_target,
)
from core.bootstrap.launch_console import emit
from core.bootstrap.launcher_config import is_pristine_core_archive
from core.bootstrap.protocols import PythonDependencyPreparer
from core.bootstrap.provisioning_arguments import (
    PROVISIONING_USAGE_ERROR,
    parse_provisioning_arguments,
)
from core.bootstrap.python_dependencies import bootstrap_python_dependencies_if_needed
from core.bootstrap.runtime_directories import (
    ensure_runtime_directory_environment,
    resolve_inherited_startup_reservation,
    resolve_startup_reservation_path,
)
from core.bootstrap.stage0_environment import (
    WINDOWS_INSTALLATION_PREPARATION_EXCEPTIONS,
    ensure_stage0_config_yaml_exists,
    ensure_stage0_soai_python_version,
    ensure_stage0_startup_reservation,
    is_running_in_soai_venv,
    is_stage0_offline_mode_enabled,
    relaunch_in_venv_or_emit_failure,
    repo_root,
    resolve_stage0_config_path,
)
from core.bootstrap.venv_paths import get_venv_path, get_venv_python_executable
from core.bootstrap.windows_managed_venv import ensure_windows_managed_venv
from core.bootstrap.windows_sqlite_runtime import ensure_windows_sqlite_runtime
from core.concurrency.deadlines import deadline_after
from core.errors.exceptions import SoAIError, StateError
from core.filesystem.local_file_trust import retain_trusted_local_path
from core.meta.paths import join_data_abs
from core.runtime.opencl_environment import configure_opencl_runtime_environment
from core.runtime.process_identity import is_management_process_command
from core.system.commands import run_argv_capture
from core.system.process_replacement import replace_current_process

__all__ = ("run_stage0_application",)


def _python_path_including_backend(repo_root_path: str) -> str:
    backend_path = os.path.join(os.path.abspath(repo_root_path), "backend")
    inherited_python_path = os.environ.get("PYTHONPATH", "")
    inherited_entries = [entry for entry in inherited_python_path.split(os.pathsep) if entry]
    normalized_backend_path = os.path.normcase(backend_path)
    for entry in inherited_entries:
        if os.path.normcase(os.path.abspath(entry)) == normalized_backend_path:
            return inherited_python_path
    return os.pathsep.join([backend_path, *inherited_entries])


def _exec_bootstrap_module(repo_root_path: str, bootstrap_module: str) -> int:
    os.chdir(repo_root_path)
    os.environ["PYTHONPATH"] = _python_path_including_backend(repo_root_path)
    return replace_current_process(
        [sys.executable, "-P", "-m", bootstrap_module, *sys.argv[1:]],
    )


def run_stage0_application(
    *,
    bootstrap_module: str,
    entrypoint_path: str,
    initial_user_bootstrap_module: str | None = None,
    dependency_preparer: PythonDependencyPreparer | None = None,
    check_transaction_admission: Callable[[str], None] | None = None,
) -> int:
    repo_root_path = repo_root()
    provisioning = parse_provisioning_arguments(sys.argv[1:])
    if provisioning is not None:
        if provisioning.action == "invalid":
            emit("ERROR", PROVISIONING_USAGE_ERROR)
            return 2
        if initial_user_bootstrap_module is None:
            emit("ERROR", "Offline initial-user provisioning is unavailable in this edition.")
            return 2
        python_executable = get_venv_python_executable(get_venv_path(repo_root_path))
        if not os.path.isfile(python_executable):
            emit(
                "ERROR",
                "The installed managed Python runtime is missing. Repair the installed edition before provisioning.",
            )
            return 1
        os.chdir(repo_root_path)
        os.environ["PYTHONPATH"] = _python_path_including_backend(repo_root_path)
        return replace_current_process(
            [python_executable, "-P", "-m", initial_user_bootstrap_module, *sys.argv[1:]]
        )
    if os.name == "nt" and contains_install_command_or_option(sys.argv[1:]):
        if check_transaction_admission is None:
            emit("ERROR", "Installation transaction admission is unavailable in this edition.")
            return 1
        try:
            parsed_args = parse_install_arguments(
                sys.argv[1:], default_target=repo_root_path, current_directory=os.getcwd()
            )
            if parsed_args.command == "install":
                same_root = validate_installation_source_target(repo_root_path, parsed_args.target)
                if not same_root and os.path.lexists(
                    os.path.join(repo_root_path, ".soai_install_in_progress")
                ):
                    raise ValueError(
                        "The source installation is incomplete. Repair it before installing another target."
                    )
            if parsed_args.command == "install":
                os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
                return _exec_bootstrap_module(repo_root_path, bootstrap_module)
            return _prepare_windows_installation(
                repo_root_path,
                bootstrap_module,
                check_transaction_admission,
                dependency_preparer or bootstrap_python_dependencies_if_needed,
            )
        except WINDOWS_INSTALLATION_PREPARATION_EXCEPTIONS as exception:
            emit("ERROR", f"Windows installation preparation failed: {exception}")
            return 1
    if (
        not contains_install_command_or_option(sys.argv[1:])
        and not contains_install_deps_flag(sys.argv[1:])
        and not is_management_process_command(sys.argv[1:])
    ):
        reservation_failure: OSError | SoAIError | None = None
        try:
            if os.name == "nt" and check_transaction_admission is not None:
                install_lock = join_data_abs(
                    repo_root_path, "state", "locks", "soai.install.lock.d"
                )
                incomplete_marker = os.path.join(repo_root_path, ".soai_install_in_progress")
                orphaned_runtime = resolve_inherited_startup_reservation(
                    repo_root_path
                ) is None and os.path.lexists(resolve_startup_reservation_path(repo_root_path))
                if (
                    os.path.lexists(install_lock)
                    or os.path.lexists(incomplete_marker)
                    or orphaned_runtime
                ):
                    if not recover_windows_startup_install_lock(
                        repo_root_path, check_transaction_admission
                    ):
                        raise StateError("Another installation or startup still owns SoAI.")
            ensure_stage0_startup_reservation(repo_root_path)
        except (OSError, SoAIError) as exception:
            reservation_failure = exception
        if reservation_failure is not None:
            emit(
                "ERROR",
                "Startup ownership is busy or needs repair. Complete the active maintenance or recover the installation before starting.",
            )
            return 1
    configure_opencl_runtime_environment()
    try:
        if not is_pristine_core_archive(repo_root_path):
            ensure_stage0_config_yaml_exists(repo_root_path)
    except (OSError, SoAIError, ValueError) as exception:
        emit("ERROR", f"Could not prepare the startup configuration: {exception}")
        return 1
    runtime_directories = ensure_runtime_directory_environment(repo_root_path)
    running_in_managed_runtime = is_running_in_soai_venv(repo_root_path)
    if os.name == "nt" and not running_in_managed_runtime:
        sqlite_bootstrap_error: str | None = None
        try:
            ensure_windows_sqlite_runtime(
                repo_root_path,
                runtime_directories,
                python_executable=sys.executable,
                offline_mode=is_stage0_offline_mode_enabled(repo_root_path),
            )
        except (OSError, ValueError, SoAIError) as exception:
            sqlite_bootstrap_error = f"{type(exception).__name__}: {exception}"
        if sqlite_bootstrap_error is not None:
            emit(
                "ERROR",
                f"FATAL: Windows SQLite bootstrap failed: {sqlite_bootstrap_error}",
            )
            return 1
        return _exec_bootstrap_module(repo_root_path, bootstrap_module)
    if not running_in_managed_runtime:
        launched = relaunch_in_venv_or_emit_failure(
            repo_root_path,
            entrypoint_path=entrypoint_path,
        )
        return 0 if launched else 1
    python_version_error: str | None = None
    try:
        ensure_stage0_soai_python_version()
    except RuntimeError as exception:
        python_version_error = str(exception)
    if python_version_error is not None:
        emit("ERROR", f"FATAL: {python_version_error}")
        return 1
    dependency_error: str | None = None
    changed = False
    try:
        prepare_dependencies = dependency_preparer or bootstrap_python_dependencies_if_needed
        changed = prepare_dependencies(repo_root_path)
    except (
        OSError,
        RuntimeError,
        ValueError,
        SoAIError,
        subprocess.CalledProcessError,
    ) as exception:
        dependency_error = str(exception)
    if dependency_error is not None:
        emit("ERROR", f"FATAL: Python dependency bootstrap failed: {dependency_error}")
        return 1
    if changed and not contains_install_deps_flag(sys.argv[1:]):
        emit("INFO", "SoAI Python runtime dependencies are ready.")
    return _exec_bootstrap_module(repo_root_path, bootstrap_module)


def _prepare_windows_installation(
    repo_root_path: str,
    bootstrap_module: str,
    check_transaction_admission: Callable[[str], None],
    dependency_preparer: PythonDependencyPreparer,
) -> int:
    with ExitStack() as resources:
        lock = admit_windows_installation_preparation(
            repo_root_path, check_transaction_admission, resources
        )
        try:
            retain_trusted_local_path(resolve_stage0_config_path(repo_root_path), resources)
            retain_trusted_local_path(get_venv_path(repo_root_path), resources)
            configure_opencl_runtime_environment()
            if not is_pristine_core_archive(repo_root_path):
                ensure_stage0_config_yaml_exists(repo_root_path)
            ensure_runtime_directory_environment(repo_root_path, protected_paths=resources)
            python_executable = ensure_windows_managed_venv(repo_root_path)
            dependency_preparer(repo_root_path, python_executable=python_executable)
            os.chdir(repo_root_path)
            os.environ["PYTHONPATH"] = _python_path_including_backend(repo_root_path)
            result = replace_current_process(
                [python_executable, "-P", "-m", bootstrap_module, *sys.argv[1:]]
            )
            if result == 0 and lock is not None:
                for phase in ("migrations", "publish"):
                    completion = run_argv_capture(
                        [
                            python_executable,
                            "-P",
                            "-m",
                            "app.windows_install_completion",
                            *sys.argv[1:],
                            f"--soai-completion-phase={phase}",
                        ],
                        cwd=repo_root_path,
                        timeout=1200,
                        deadline=deadline_after(1200),
                        encoding="utf-8",
                        errors="replace",
                        on_output_line=_forward_completion_output,
                    )
                    if completion.return_code != 0:
                        return completion.return_code
            return result
        finally:
            if lock is not None:
                release_lock_dir(lock)


def _forward_completion_output(line: str) -> None:
    sys.stdout.write(f"{line}\n")
    sys.stdout.flush()
