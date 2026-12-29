"""SoAI - Runtime bootstrap entrypoint after managed dependencies [backend/app/bootstrap_entrypoint.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
import subprocess
import sys
import warnings
from functools import partial

from app.bootstrap_windows_install import prepare_windows_install_command
from app.cli.startup_flags import handle_information_cli_request, requests_background_start
from app.installation_transaction_admission import (
    prepare_fresh_core_archive_database,
    reject_unfinished_installation_transactions,
)
from app.updater.installation_runtime_protection import prepare_installation_python_dependencies
from core.bootstrap.backend_bytecode import compile_backend_bytecode
from core.bootstrap.background import contains_background_flag, launch_background
from core.bootstrap.install_deps_flags import contains_install_deps_flag
from core.bootstrap.install_deps_windows import (
    WindowsInstallDepsSession,
    begin_windows_install_deps,
)
from core.bootstrap.install_diagnostics import read_install_diagnostics_context
from core.bootstrap.launch_console import emit
from core.bootstrap.launcher import bootstrap_if_needed
from core.bootstrap.provisioning_arguments import (
    PROVISIONING_USAGE_ERROR,
    parse_provisioning_arguments,
)
from core.bootstrap.runtime_directories import ensure_runtime_directory_environment
from core.bootstrap.stage0_environment import (
    WINDOWS_INSTALLATION_PREPARATION_EXCEPTIONS,
    ensure_stage0_soai_python_version,
    is_running_in_soai_venv,
    relaunch_in_venv_or_emit_failure,
    repo_root,
)
from core.bootstrap.windows_managed_venv import ensure_windows_managed_venv
from core.errors.exceptions import SoAIError
from core.platform.os import is_windows
from core.runtime.opencl_environment import configure_opencl_runtime_environment
from core.security.public_text_redaction import redact_public_text_fragments
from core.system.process_replacement import replace_current_process

__all__ = ("main",)


def main(
    *,
    runtime_cli_module: str = "app.cli.entrypoint",
    managed_entrypoint_path: str | None = None,
    expected_edition: str = "soai-core",
    post_update_hook_module: str = "app.updater.post_update_hook",
) -> int:
    information_exit_code = handle_information_cli_request(
        sys.argv[1:],
        program_name=os.path.basename(sys.argv[0]),
    )
    if information_exit_code is not None:
        return information_exit_code
    provisioning = parse_provisioning_arguments(sys.argv[1:])
    if provisioning is not None:
        if expected_edition != "soai-core":
            emit("ERROR", "Offline initial-user provisioning is unavailable in this edition.")
            return 2
        if provisioning.action == "invalid":
            emit("ERROR", PROVISIONING_USAGE_ERROR)
            return 2
        return replace_current_process(
            [sys.executable, "-P", "-m", runtime_cli_module, *sys.argv[1:]]
        )
    install_dependencies = contains_install_deps_flag(sys.argv[1:])
    ensure_stage0_soai_python_version()
    configure_opencl_runtime_environment()
    warnings.filterwarnings(
        "ignore",
        message=r"pkg_resources is deprecated as an API\..*",
        category=UserWarning,
        module=r"tika(\..*)?$",
    )
    repo_root_path = repo_root()
    windows_install_args = prepare_windows_install_command(repo_root_path)
    if isinstance(windows_install_args, int):
        return windows_install_args
    windows_install_deps_session: WindowsInstallDepsSession | None = None
    if (
        is_windows()
        and windows_install_args is not None
        and windows_install_args.command == "install-deps"
    ):
        try:
            windows_install_deps_session = begin_windows_install_deps(
                repo_root_path,
                windows_install_args,
                reject_unfinished_installation_transactions,
                expected_edition=expected_edition,
                post_update_hook_module=post_update_hook_module,
            )
        except WINDOWS_INSTALLATION_PREPARATION_EXCEPTIONS as exception:
            emit("ERROR", f"FATAL: Install dependency preflight failed: {exception}")
            return 1

    try:
        ensure_runtime_directory_environment(repo_root_path)
        background_mode = (
            not install_dependencies
            and contains_background_flag(sys.argv[1:])
            and requests_background_start(sys.argv[1:])
        )
        if background_mode:
            emit(
                "INFO",
                "SoAI is starting in background mode. Check soai.log for detailed runtime logs.",
            )
        if not is_running_in_soai_venv(repo_root_path):
            if is_windows():
                try:
                    ensure_windows_managed_venv(repo_root_path)
                except (OSError, SoAIError, subprocess.SubprocessError, ValueError) as exception:
                    message = " ".join(
                        (
                            "FATAL: Windows managed environment bootstrap failed:",
                            f"{type(exception).__name__}: {exception}",
                        ),
                    )
                    emit(
                        "ERROR",
                        message,
                    )
                    return 1
            launched = relaunch_in_venv_or_emit_failure(
                repo_root_path,
                entrypoint_path=(
                    managed_entrypoint_path or os.path.join(repo_root_path, "backend", "main.py")
                ),
            )
            return 0 if launched else 1

        try:
            posix_install_deps = install_dependencies and not is_windows()
            diagnostics = read_install_diagnostics_context() if posix_install_deps else None
            if expected_edition == "soai-core":
                prepare_fresh_core_archive_database(
                    repo_root_path, sys.argv[1:], diagnostics=diagnostics
                )
            bootstrap_if_needed(
                repo_root_path,
                diagnostics=diagnostics,
                runtime_artifacts_module=(
                    "app.updater.installation_artifact_protection"
                    if is_windows()
                    else "core.bootstrap.runtime_artifacts_cli"
                ),
                dependency_preparer=partial(
                    prepare_installation_python_dependencies,
                    verify_environment=is_windows() and install_dependencies,
                ),
            )
        except KeyboardInterrupt:
            if windows_install_deps_session is not None:
                windows_install_deps_session.fail(
                    "managed-runtime",
                    "SoAI managed runtime preparation was interrupted.",
                )
            emit("WARN", "Bootstrap interrupted by user.")
            return 130
        except (
            OSError,
            RuntimeError,
            SoAIError,
            ValueError,
            subprocess.CalledProcessError,
        ) as exception:
            if windows_install_deps_session is not None:
                windows_install_deps_session.fail(
                    "managed-runtime",
                    "SoAI managed runtime preparation failed.",
                )
            emit("ERROR", redact_public_text_fragments(f"Bootstrap failed: {exception}"))
            return 1

        if install_dependencies:
            emit("INFO", "Preparing SoAI backend bytecode...")
            try:
                compile_backend_bytecode(
                    repo_root_path,
                    progress=lambda entries: emit("INFO", f"Prepared backend bytecode: {entries}"),
                )
            except (SoAIError, OSError) as exception:
                emit(
                    "WARN",
                    f"Backend bytecode preparation failed; SoAI compiles on demand: {exception}",
                )

        if windows_install_deps_session is not None:
            try:
                windows_install_deps_session.complete(sys.executable)
            except (OSError, RuntimeError, subprocess.SubprocessError) as exception:
                windows_install_deps_session.fail(
                    "migration-hook",
                    "SoAI V1 post-install migration hook failed.",
                )
                emit("ERROR", f"FATAL: Install dependency completion failed: {exception}")
                return 1

        if install_dependencies:
            emit("INFO", "SoAI runtime dependency installation completed.")
            return 0

        if background_mode:
            emit("INFO", "Virtual environment is ready. Launching SoAI in background...")
            return launch_background(
                repo_root_path,
                expected_edition=expected_edition,
                entrypoint_path=managed_entrypoint_path,
            )

        if "SOAI_BOOTSTRAP_DONE" not in os.environ:
            os.environ["SOAI_BOOTSTRAP_DONE"] = "1"
        os.chdir(os.path.join(repo_root_path, "backend"))
        try:
            return replace_current_process(
                [sys.executable, "-m", runtime_cli_module, *sys.argv[1:]],
            )
        except (OSError, ValueError) as exception:
            emit(
                "ERROR",
                f"FATAL: Failed to exec CLI entrypoint: {type(exception).__name__}: {exception}",
            )
            return 1
    finally:
        if windows_install_deps_session is not None:
            windows_install_deps_session.release()


if __name__ == "__main__":
    raise SystemExit(main())
