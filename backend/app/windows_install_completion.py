"""SoAI - Complete Windows install dependency phases [backend/app/windows_install_completion.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
import sys
from contextlib import ExitStack

from core.bootstrap.install_arguments import parse_install_arguments
from core.bootstrap.install_deps_windows import WindowsInstallDepsSession
from core.bootstrap.install_locks import inherited_install_lock_is_valid
from core.bootstrap.install_status import InstallStatusOptions, InstallStatusReporter
from core.errors.exceptions import SoAIError, StateError
from core.filesystem.open_files import read_regular_file_no_symlink
from core.meta.paths import join_data_abs
from core.serialization.json_parsing import parse_json_value

__all__ = ("complete_windows_install_deps",)


def complete_windows_install_deps() -> int:
    repo_root_path = os.path.abspath(os.getcwd())
    lock_dir = join_data_abs(repo_root_path, "state", "locks", "soai.install.lock.d")
    if not inherited_install_lock_is_valid(lock_dir):
        raise StateError("Dependency completion requires its verified installation owner.")
    phase_arguments = [
        argument for argument in sys.argv[1:] if argument.startswith("--soai-completion-phase=")
    ]
    if len(phase_arguments) != 1:
        raise StateError("Dependency completion requires exactly one internal completion phase.")
    phase = phase_arguments[0].partition("=")[2]
    if phase not in {"migrations", "publish"}:
        raise StateError("Dependency completion phase is invalid.")
    install_arguments = [
        argument for argument in sys.argv[1:] if not argument.startswith("--soai-completion-phase=")
    ]
    parsed = parse_install_arguments(
        install_arguments, default_target=repo_root_path, current_directory=repo_root_path
    )
    if parsed.command != "install-deps":
        raise StateError("Dependency completion requires the original install-deps operation.")
    status_path = parsed.status_file or join_data_abs(
        repo_root_path, "state", "install-status.json"
    )
    status = parse_json_value(
        read_regular_file_no_symlink(status_path, max_bytes=65536),
        field="installation status",
        strict_utf8=True,
        reject_duplicate_keys=True,
    )
    if not isinstance(status, dict):
        raise StateError("Dependency completion has no valid preparation result.")
    operation_id = status.get("operation_id")
    completed_stages = status.get("completed_stages")
    if status.get("schema_version") != 1 or status.get("operation") != "install-deps":
        raise StateError("Dependency completion requires the successful preparation result.")
    if not isinstance(operation_id, str) or not operation_id:
        raise StateError("Dependency completion requires its original operation identity.")
    if not isinstance(completed_stages, list) or not all(
        isinstance(stage, str) for stage in completed_stages
    ):
        raise StateError("Dependency completion requires its recorded preparation stages.")
    status_stage = status.get("stage")
    status_state = status.get("state")
    if phase == "migrations":
        if (
            "migration-hook" in completed_stages
            and status_stage in {"migration-hook", "complete"}
            and status_state in {"completed", "started", "failed"}
        ):
            return 0
        if "runtime-artifacts" not in completed_stages or not (
            (status_stage == "runtime-artifacts" and status_state == "completed")
            or (status_stage == "migration-hook" and status_state in {"started", "failed"})
        ):
            raise StateError("Dependency migrations require successful runtime preparation.")
    else:
        if status_stage == "complete" and status_state == "completed":
            return 0
        if (
            not (
                (status_stage == "migration-hook" and status_state == "completed")
                or (status_stage == "complete" and status_state in {"started", "failed"})
            )
            or "migration-hook" not in completed_stages
        ):
            raise StateError("Dependency completion requires successful installation migrations.")
    reporter = InstallStatusReporter(
        InstallStatusOptions(
            silent=parsed.silent, json_events=parsed.json_events, status_file=parsed.status_file
        ),
        operation_id=operation_id,
        completed_stages=[stage for stage in completed_stages if isinstance(stage, str)],
    )
    with ExitStack() as resources:
        session = WindowsInstallDepsSession(repo_root_path, reporter, lock_dir, None, resources)
        try:
            if phase == "migrations":
                session.run_migrations(sys.executable)
            else:
                session.publish_success()
        except (OSError, SoAIError, ValueError):
            if phase == "migrations":
                session.fail(
                    "migration-hook",
                    "SoAI post-install migration failed. Repair SoAI with its Windows installer.",
                )
            elif os.path.lexists(os.path.join(repo_root_path, ".soai_install_in_progress")):
                session.fail(
                    "complete",
                    "SoAI installation completion could not be committed. Repair SoAI with its Windows installer.",
                )
            raise
    return 0


if __name__ == "__main__":
    raise SystemExit(complete_windows_install_deps())
