"""SoAI - Windows installation command preparation [backend/app/bootstrap_windows_install.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
import subprocess
import sys
from functools import partial

from app.installation_transaction_admission import reject_unfinished_installation_transactions
from core.bootstrap.install_arguments import (
    ParsedInstallArguments,
    contains_install_command_or_option,
    parse_install_arguments,
)
from core.bootstrap.install_deps_windows import (
    prepare_windows_install_source,
    run_windows_post_install_migrations,
)
from core.bootstrap.install_locks import build_install_lock_environment
from core.bootstrap.install_payload import (
    INSTALL_MANIFEST_FILENAME,
    validate_installation_source_target,
)
from core.bootstrap.install_windows import (
    default_windows_install_target,
    install_to_target,
    wait_for_windows_install_to_finish,
)
from core.bootstrap.launch_console import emit
from core.bootstrap.venv_paths import get_venv_path, get_venv_python_executable
from core.errors.exceptions import SoAIError
from core.meta.paths import join_data_abs
from core.meta.version import __version__
from core.platform.os import is_windows
from core.security.public_text_redaction import redact_public_text_fragments
from core.system.commands import run_argv_capture

__all__ = ("prepare_windows_install_command",)


def prepare_windows_install_command(repo_root_path: str) -> ParsedInstallArguments | int | None:
    if not is_windows():
        return None
    try:
        if not contains_install_command_or_option(sys.argv[1:]):
            wait_for_windows_install_to_finish(
                repo_root_path, reject_unfinished_installation_transactions
            )
            return None
        parsed_args = parse_install_arguments(
            sys.argv[1:],
            default_target=default_windows_install_target(),
            current_directory=os.getcwd(),
        )
        if parsed_args.command == "install":
            source_identity = prepare_windows_install_source(
                repo_root_path,
                reject_unfinished_installation_transactions,
                same_root=validate_installation_source_target(repo_root_path, parsed_args.target),
            )
            existing_installation = any(
                os.path.isfile(os.path.join(parsed_args.target, *components))
                for components in (("backend", "main.py"), (INSTALL_MANIFEST_FILENAME,))
            )

            def run_upgrade_operation(operation: str, staging: str | None = None) -> None:
                target = parsed_args.target
                if not existing_installation and operation != "finish":
                    return
                if operation == "stop" and os.path.normcase(
                    os.path.abspath(target)
                ) == os.path.normcase(os.path.abspath(repo_root_path)):
                    return
                environment = dict(os.environ)
                environment.update(
                    build_install_lock_environment(
                        join_data_abs(target, "state", "locks", "soai.install.lock.d")
                    )
                )
                if operation == "finish":
                    run_windows_post_install_migrations(
                        target,
                        get_venv_python_executable(get_venv_path(target)),
                        environment=environment,
                    )
                environment["PYTHONPATH"] = os.path.join(repo_root_path, "backend")
                command = [
                    (
                        sys.executable
                        if existing_installation
                        else get_venv_python_executable(get_venv_path(target))
                    ),
                    "-B",
                    "-P",
                    "-c",
                    """import sys
from app.updater.software_update.recovery_bootstrap import resolve_update_recovery_package_paths
sys.path.extend(resolve_update_recovery_package_paths(sys.argv[1]))
from app.updater.installation_plugin_upgrade import main
raise SystemExit(main(sys.argv[2:]))
""",
                    target,
                    operation,
                    "--base-path",
                    target,
                    "--edition",
                    "soai-core",
                ]
                if staging is not None:
                    command.extend(["--source", repo_root_path, "--staged", staging])
                if operation == "stop":
                    command.extend(["--target-version", __version__])
                try:
                    run_argv_capture(command, env=environment, check=True, timeout=1200)
                except subprocess.CalledProcessError as exception:
                    if isinstance(exception.stderr, str):
                        emit("ERROR", redact_public_text_fragments(exception.stderr))
                    raise

            install_to_target(
                repo_root_path,
                parsed_args,
                reject_unfinished_installation_transactions,
                prepare_staging=partial(run_upgrade_operation, "prepare"),
                finish_installation=partial(run_upgrade_operation, "finish"),
                rollback_installation=partial(run_upgrade_operation, "abort"),
                stop_installation=partial(run_upgrade_operation, "stop"),
                source_identity=source_identity,
            )
            return 0
        return parsed_args
    except (
        OSError,
        RuntimeError,
        ValueError,
        SoAIError,
        subprocess.SubprocessError,
    ) as exception:
        emit(
            "ERROR",
            f"FATAL: Windows install command failed: {type(exception).__name__}: {exception}",
        )
        return 1
