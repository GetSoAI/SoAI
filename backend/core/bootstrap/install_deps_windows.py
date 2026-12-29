"""SoAI - Windows install-deps progress session [backend/core/bootstrap/install_deps_windows.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
import sys
from collections.abc import Callable, Mapping
from contextlib import ExitStack
from dataclasses import dataclass

from core.bootstrap.install_arguments import ParsedInstallArguments
from core.bootstrap.install_lock_recovery import admit_windows_installation_preparation
from core.bootstrap.install_locks import (
    InstallDirectoryLock,
    release_lock_dir,
)
from core.bootstrap.install_payload import (
    InstallationSourceIdentity,
    read_installation_source_identity,
    remove_installation_in_progress_marker,
)
from core.bootstrap.install_status import InstallStatusOptions, InstallStatusReporter
from core.bootstrap.install_target_windows import (
    reject_running_windows_target,
)
from core.bootstrap.runtime_directories import (
    ensure_runtime_directory_environment,
    preserve_runtime_directory_environment,
)
from core.bootstrap.stage0_environment import (
    ensure_stage0_config_yaml_exists,
    is_stage0_offline_mode_enabled,
    resolve_stage0_config_path,
)
from core.bootstrap.windows_sqlite_runtime import ensure_windows_sqlite_runtime
from core.concurrency.deadlines import deadline_after
from core.errors.exceptions import ProcessError, ProcessGroupCleanupError, StateError
from core.filesystem.local_file_trust import retain_trusted_local_path
from core.meta.paths import join_data_abs
from core.meta.version import __version__
from core.system.commands import run_argv_capture

__all__ = (
    "WindowsInstallDepsSession",
    "begin_windows_install_deps",
    "run_windows_post_install_migrations",
    "prepare_windows_install_source",
)


@dataclass(slots=True)
class WindowsInstallDepsSession:
    repo_root_path: str
    reporter: InstallStatusReporter
    lock_dir: str
    owned_lock: InstallDirectoryLock | None
    mutation_scope: ExitStack
    post_update_hook_module: str = "app.updater.post_update_hook"

    def complete(self, python_executable: str) -> None:
        self.emit("managed-runtime", "completed", "SoAI managed runtime is ready.")
        self.emit("runtime-artifacts", "started", "Provisioning SoAI runtime artifacts...")
        self.emit("runtime-artifacts", "completed", "SoAI runtime artifacts are ready.")
        if self.owned_lock is not None:
            self.finish(python_executable)
        self.release()

    def finish(self, python_executable: str) -> None:
        self.run_migrations(python_executable)
        self.publish_success()

    def run_migrations(self, python_executable: str) -> None:
        self.emit("migration-hook", "started", "Running SoAI V1 post-install migration hook...")
        run_windows_post_install_migrations(
            self.repo_root_path, python_executable, hook_module=self.post_update_hook_module
        )
        self.emit("migration-hook", "completed", "SoAI V1 post-install migration hook completed.")

    def publish_success(self) -> None:
        self.emit("complete", "started", "Finalizing SoAI dependency installation...")
        remove_installation_in_progress_marker(self.repo_root_path)
        self.emit("complete", "completed", "SoAI dependency installation completed successfully.")

    def fail(self, stage: str, message: str) -> None:
        try:
            self.emit(stage, "failed", message)
        finally:
            self.release()

    def emit(self, stage: str, state: str, message: str) -> None:
        self.reporter.emit_stage(
            install_root=self.repo_root_path,
            operation="install-deps",
            stage=stage,
            state=state,
            message=message,
        )

    def release(self) -> None:
        lock = self.owned_lock
        if lock is None:
            self.mutation_scope.close()
            return
        self.owned_lock = None
        try:
            release_lock_dir(lock)
        finally:
            self.mutation_scope.close()


def prepare_windows_install_source(
    repo_root_path: str,
    check_transaction_admission: Callable[[str], None],
    *,
    same_root: bool,
) -> InstallationSourceIdentity:
    source_identity: InstallationSourceIdentity | None = None

    def check_source_admission(root: str) -> None:
        nonlocal source_identity
        check_transaction_admission(root)
        source_identity = read_installation_source_identity(root)
        if source_identity.version != __version__:
            raise StateError(
                "Source release does not match the invoked bootstrap. Use a verified installer."
            )

    with ExitStack() as resources:
        lock = admit_windows_installation_preparation(
            repo_root_path, check_source_admission, resources
        )
        if lock is None:
            raise StateError("Source preparation cannot transfer borrowed ownership to its target.")
        resources.callback(release_lock_dir, lock)
        try:
            if source_identity is None:
                raise StateError("Source admission did not establish its release identity.")
            with preserve_runtime_directory_environment():
                retain_trusted_local_path(resolve_stage0_config_path(repo_root_path), resources)
                ensure_stage0_config_yaml_exists(repo_root_path)
                directories = ensure_runtime_directory_environment(
                    repo_root_path, protected_paths=resources
                )
                ensure_windows_sqlite_runtime(
                    repo_root_path,
                    directories,
                    python_executable=sys.executable,
                    offline_mode=is_stage0_offline_mode_enabled(repo_root_path),
                )
            if not same_root:
                remove_installation_in_progress_marker(repo_root_path)
            return source_identity
        except ProcessGroupCleanupError as exception:
            retained = resources.pop_all()

            async def release_verified_source() -> None:
                retained.close()

            exception.owned_cleanup_callbacks.append(release_verified_source)
            raise


def begin_windows_install_deps(
    repo_root_path: str,
    parsed_args: ParsedInstallArguments,
    check_transaction_admission: Callable[[str], None],
    *,
    expected_edition: str = "soai-core",
    post_update_hook_module: str = "app.updater.post_update_hook",
) -> WindowsInstallDepsSession:
    lock_dir = join_data_abs(repo_root_path, "state", "locks", "soai.install.lock.d")
    mutation_scope = ExitStack()
    owned_lock: InstallDirectoryLock | None = None
    admitted = False
    try:
        owned_lock = admit_windows_installation_preparation(
            repo_root_path, check_transaction_admission, mutation_scope
        )
        admitted = True
    finally:
        if not admitted:
            try:
                if owned_lock is not None:
                    release_lock_dir(owned_lock)
            finally:
                mutation_scope.close()
    reporter = InstallStatusReporter(
        InstallStatusOptions(
            silent=parsed_args.silent,
            json_events=parsed_args.json_events,
            status_file=parsed_args.status_file,
        ),
    )
    session = WindowsInstallDepsSession(
        repo_root_path=repo_root_path,
        reporter=reporter,
        lock_dir=lock_dir,
        owned_lock=owned_lock,
        mutation_scope=mutation_scope,
        post_update_hook_module=post_update_hook_module,
    )
    try:
        session.emit("preflight", "started", "Checking SoAI runtime state...")
        reject_running_windows_target(repo_root_path, expected_edition=expected_edition)
        session.emit("preflight", "completed", "SoAI is not running.")
        session.emit("managed-runtime", "started", "Preparing SoAI managed runtime...")
    except StateError:
        message = "Refusing to install dependencies while SoAI is starting or running."
        try:
            session.fail("preflight", message)
        except OSError:
            session.release()
        raise
    except (OSError, ValueError):
        session.release()
        raise
    return session


def run_windows_post_install_migrations(
    repo_root_path: str,
    python_executable: str,
    *,
    hook_module: str = "app.updater.post_update_hook",
    environment: Mapping[str, str] | None = None,
) -> None:
    env = dict(os.environ if environment is None else environment)
    env_python_path = env.get("PYTHONPATH", "")
    backend_path = os.path.join(repo_root_path, "backend")
    if env_python_path:
        python_path = f"{backend_path}{os.pathsep}{env_python_path}"
    else:
        python_path = backend_path
    env["PYTHONPATH"] = python_path
    result = run_argv_capture(
        [python_executable, "-P", "-m", hook_module],
        cwd=repo_root_path,
        env=env,
        encoding="utf-8",
        errors="replace",
        timeout=1200,
        deadline=deadline_after(1200),
    )
    if result.return_code != 0:
        stderr = result.stderr.strip()
        stdout = result.stdout.strip()
        detail = stderr or stdout or "post-update hook failed without output"
        raise ProcessError(
            "SoAI post-install migration hook failed.",
            details={"detail": detail, "return_code": result.return_code},
            operation="bootstrap.install_deps.post_update_hook",
        )
