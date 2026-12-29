"""SoAI - Windows install command implementation [backend/core/bootstrap/install_windows.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
import subprocess
import sys
import time
from collections.abc import Callable
from contextlib import ExitStack

from core.bootstrap.disk_reservation_provider import (
    create_bootstrap_disk_reservation_provider,
)
from core.bootstrap.install_arguments import ParsedInstallArguments
from core.bootstrap.install_lock_recovery import (
    recover_windows_install_lock,
    recover_windows_startup_install_lock,
)
from core.bootstrap.install_locks import (
    FRESH_INSTALLATION_TARGET_ENV,
    LOCK_TIMEOUT_SECONDS,
    acquire_lock_dir,
    build_install_lock_environment,
    guard_windows_installer_gate,
    lock_dir_has_live_owner,
    release_lock_dir,
)
from core.bootstrap.install_payload import (
    InstallationSourceIdentity,
    read_installation_source_identity,
    remove_installation_in_progress_marker,
    validate_existing_install_edition,
    validate_installation_source_target,
    write_installation_in_progress_marker,
)
from core.bootstrap.install_payload_transaction import copy_managed_payload
from core.bootstrap.install_status import InstallStatusOptions, InstallStatusReporter
from core.bootstrap.install_target_windows import (
    normalize_windows_install_target,
    recognizable_windows_install_target,
    reject_running_windows_target,
    validate_windows_install_target,
    validate_windows_launcher_configuration,
    validate_windows_upgrade_access,
)
from core.bootstrap.lock import INSTALLATION_TRANSACTION_LOCK_FILENAME, acquire_interprocess_lock
from core.bootstrap.windows_installation_support import stage_windows_installation_support
from core.concurrency.deadlines import deadline_after
from core.errors.exceptions import (
    ConflictError,
    ProcessGroupCleanupError,
    SoAIError,
    SoAITimeoutError,
    StateError,
    ValidationError,
)
from core.files.windows_managed_path_handles import (
    create_retained_windows_directories,
    retain_windows_path_ancestors,
)
from core.filesystem.path_coercion import normalize_filesystem_path
from core.meta.paths import join_data_abs
from core.system.commands import run_argv_capture
from core.timing.sleep import sleep_seconds

__all__ = (
    "default_windows_install_target",
    "install_to_target",
    "run_target_install_deps",
    "wait_for_windows_install_to_finish",
)


def default_windows_install_target() -> str:
    program_files = os.environ.get("ProgramFiles", "").strip()
    if not program_files:
        system_drive = os.environ.get("SystemDrive", "C:").strip() or "C:"
        program_files = os.path.join(system_drive, "Program Files")
    return os.path.abspath(os.path.join(program_files, "SoAI"))


def wait_for_windows_install_to_finish(
    repo_root_path: str,
    check_transaction_admission: Callable[[str], None],
) -> None:
    marker_path = os.path.join(repo_root_path, ".soai_install_in_progress")
    lock_dir = join_data_abs(repo_root_path, "state", "locks", "soai.install.lock.d")
    started = time.monotonic()
    while os.path.isfile(marker_path) or os.path.isdir(lock_dir):
        if time.monotonic() - started >= LOCK_TIMEOUT_SECONDS:
            raise SoAITimeoutError(
                "Timed out waiting for SoAI installation ownership to clear.",
                details={"marker_path": marker_path, "lock_dir": lock_dir},
                operation="bootstrap.install.wait_for_install_to_finish",
            )
        try:
            available = recover_windows_startup_install_lock(
                repo_root_path, check_transaction_admission
            )
        except ConflictError as exception:
            if not lock_dir_has_live_owner(lock_dir):
                raise StateError(
                    "An interrupted SoAI installation or update requires recovery. Run the SoAI installer again before starting.",
                    details={"marker_path": marker_path, "lock_dir": lock_dir},
                    operation="bootstrap.install.wait_for_install_to_finish",
                ) from exception
            sleep_seconds(1.0)
            continue
        if not available:
            sleep_seconds(1.0)


def install_to_target(
    source_root: str,
    parsed_args: ParsedInstallArguments,
    check_transaction_admission: Callable[[str], None],
    prepare_staging: Callable[[str], None] | None = None,
    finish_installation: Callable[[], None] | None = None,
    rollback_installation: Callable[[], None] | None = None,
    stop_installation: Callable[[], None] | None = None,
    source_identity: InstallationSourceIdentity | None = None,
) -> None:
    source_identity = source_identity or read_installation_source_identity(source_root)
    source_version = source_identity.version
    target_root = normalize_windows_install_target(parsed_args.target)
    validate_installation_source_target(source_root, target_root)
    reporter = InstallStatusReporter(
        InstallStatusOptions(
            silent=parsed_args.silent,
            json_events=parsed_args.json_events,
            status_file=parsed_args.status_file,
        ),
    )
    validate_windows_install_target(target_root, create=False)
    if not recognizable_windows_install_target(target_root):
        raise ValidationError(
            "Install target exists but is not an empty or recognizable SoAI directory.",
            details={"target_root": target_root},
            operation="bootstrap.install.validate_target",
        )
    mutation_scope = ExitStack()
    admitted = False
    try:
        mutation_scope.enter_context(guard_windows_installer_gate())
        retain_windows_path_ancestors(source_root, mutation_scope)
        if read_installation_source_identity(source_root) != source_identity:
            raise StateError(
                "Source release changed after preparation. Retry from a verified release."
            )
        retain_windows_path_ancestors(target_root, mutation_scope)
        validate_windows_install_target(target_root, create=False)
        if not recognizable_windows_install_target(target_root):
            raise ValidationError("Install target changed before exclusive admission.")
        fresh_target = not os.path.exists(target_root) or not os.listdir(target_root)
        if not fresh_target:
            validate_windows_upgrade_access(target_root, target_version=source_version)
        create_retained_windows_directories(target_root, mutation_scope)
        validate_windows_install_target(target_root)
        create_retained_windows_directories(join_data_abs(target_root, "locks"), mutation_scope)
        create_retained_windows_directories(
            join_data_abs(target_root, "state", "locks"), mutation_scope
        )
        with acquire_interprocess_lock(
            join_data_abs(target_root, "locks", INSTALLATION_TRANSACTION_LOCK_FILENAME),
            timeout_sec=30.0,
        ):
            check_transaction_admission(target_root)
            validate_windows_launcher_configuration(source_root, target_root)
            recover_windows_install_lock(
                join_data_abs(target_root, "state", "locks", "soai.install.lock.d"),
                os.path.join(source_root, "soai.exe"),
            )
            lock = acquire_lock_dir(
                join_data_abs(target_root, "state", "locks", "soai.install.lock.d")
            )
            mutation_scope.callback(release_lock_dir, lock)
        admitted = True
    finally:
        if not admitted:
            mutation_scope.close()
    lock_dir = lock.path
    try:
        prior_fresh_target = os.environ[FRESH_INSTALLATION_TARGET_ENV]
    except KeyError:
        prior_fresh_target = None
    os.environ[FRESH_INSTALLATION_TARGET_ENV] = "1" if fresh_target else "0"
    copy_succeeded = False
    cleanup_verified = True
    installation_stage = "copy"
    try:
        validate_existing_install_edition(target_root, "soai-core")
        if stop_installation is not None:
            stop_installation()
        reject_running_windows_target(target_root, expected_edition="soai-core")
        reservation_provider = create_bootstrap_disk_reservation_provider(target_root)
        write_installation_in_progress_marker(
            target_root, reservation_provider=reservation_provider
        )
        reporter.emit_stage(
            install_root=target_root,
            operation="install",
            stage="copy",
            state="started",
            message=f"Installing SoAI application files to {target_root}...",
        )

        def prepare_payload(staging_root: str) -> None:
            stage_windows_installation_support(target_root, staging_root, reservation_provider)
            if prepare_staging is not None:
                prepare_staging(staging_root)

        def complete_installation() -> None:
            nonlocal installation_stage
            reporter.emit_stage(
                install_root=target_root,
                operation="install",
                stage="copy",
                state="completed",
                message=f"SoAI application files are installed at {target_root}.",
            )
            installation_stage = "dependencies"
            reporter.emit_stage(
                install_root=target_root,
                operation="install",
                stage="dependencies",
                state="started",
                message=f"Provisioning SoAI runtime dependencies in {target_root}...",
            )
            try:
                run_target_install_deps(target_root, parsed_args, lock_dir)
            except ProcessGroupCleanupError:
                raise
            except (OSError, SoAIError, ValueError, subprocess.SubprocessError):
                reporter.emit_stage(
                    install_root=target_root,
                    operation="install",
                    stage="dependencies",
                    state="failed",
                    message=f"SoAI runtime dependency provisioning failed in {target_root}.",
                )
                remove_installation_in_progress_marker(target_root)
                raise
            reporter.emit_stage(
                install_root=target_root,
                operation="install",
                stage="dependencies",
                state="completed",
                message=f"SoAI runtime dependencies are ready in {target_root}.",
            )
            installation_stage = "complete"
            if finish_installation is not None:
                finish_installation()
            remove_installation_in_progress_marker(target_root)

        try:
            copy_managed_payload(
                source_root,
                target_root,
                reservation_provider=reservation_provider,
                edition="soai-core",
                product_version=source_version,
                core_version=source_version,
                prepare_staging=prepare_payload,
                complete_installation=complete_installation,
                rollback_installation=rollback_installation,
            )
            copy_succeeded = True
        except ProcessGroupCleanupError as exception:
            cleanup_verified = False

            async def release_verified_ownership() -> None:
                mutation_scope.close()

            exception.owned_cleanup_callbacks.append(release_verified_ownership)
            raise
        except (OSError, SoAIError, ValueError, subprocess.SubprocessError):
            if installation_stage != "dependencies":
                reporter.emit_stage(
                    install_root=target_root,
                    operation="install",
                    stage=installation_stage,
                    state="failed",
                    message=f"SoAI installation {installation_stage} failed for {target_root}.",
                )
            remove_installation_in_progress_marker(target_root)
            raise
        reporter.emit_stage(
            install_root=target_root,
            operation="install",
            stage="complete",
            state="completed",
            message=f"SoAI install completed successfully at {target_root}.",
        )
    finally:
        if prior_fresh_target is None:
            os.environ.pop(FRESH_INSTALLATION_TARGET_ENV, None)
        else:
            os.environ[FRESH_INSTALLATION_TARGET_ENV] = prior_fresh_target
        if cleanup_verified:
            if not copy_succeeded:
                remove_installation_in_progress_marker(target_root)
            mutation_scope.close()


def run_target_install_deps(
    target_root: str,
    parsed_args: ParsedInstallArguments,
    lock_dir: str,
) -> None:
    launcher_path = os.path.join(target_root, "soai.exe")
    if not os.path.isfile(normalize_filesystem_path(launcher_path)):
        raise FileNotFoundError(f"Windows install requires target launcher: {launcher_path}")
    command = [launcher_path, "install-deps"]
    if parsed_args.json_events:
        command.append("--json-events")
    if parsed_args.status_file:
        command.extend(["--status-file", parsed_args.status_file])
    if parsed_args.silent:
        command.append("--silent")
    command.extend(parsed_args.passthrough_args)
    env = dict(os.environ)
    env.update(build_install_lock_environment(lock_dir))
    result = run_argv_capture(
        command,
        cwd=target_root,
        env=env,
        timeout=7200,
        deadline=deadline_after(7200),
        encoding="utf-8",
        errors="replace",
        on_output_line=_forward_dependency_output,
    )
    if result.return_code != 0:
        raise subprocess.CalledProcessError(
            result.return_code, command, output=result.stdout, stderr=result.stderr
        )


def _forward_dependency_output(line: str) -> None:
    sys.stdout.write(f"{line}\n")
    sys.stdout.flush()
