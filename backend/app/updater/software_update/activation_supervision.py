"""SoAI - Candidate activation supervision and failed-start restoration [backend/app/updater/software_update/activation_supervision.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import TYPE_CHECKING

from app.updater.soai_instance import wait_for_instance_lock_release
from app.updater.soai_process import start_soai
from app.updater.software_update.activation_identity import UpdateActivationIdentity
from app.updater.software_update.activation_state import (
    activation_commit_lock_path,
    activation_process_path,
    activation_receipt_path,
    find_pending_update_activation,
)
from app.updater.software_update.install_transaction import finalize_update_transaction
from app.updater.software_update.install_transaction_state import (
    ACTIVATION_FAILED_MARKER,
    SUCCESS_COMPLETE_MARKER,
    AppliedUpdateTransaction,
    marker_path,
    validate_transaction_markers,
    write_marker,
)
from core.bootstrap.lock import acquire_interprocess_lock
from core.concurrency.deadlines import deadline_after
from core.errors.exceptions import StateError
from core.process.termination import (
    poll_process_exit_without_reaping,
    terminate_process_and_wait,
)
from core.runtime.instance_record import (
    RuntimeInstanceRecord,
    create_runtime_instance_record,
    read_runtime_instance_record,
    read_verified_runtime_instance_record,
    runtime_record_matches_process_tree,
)
from core.system.systemd_service_control import (
    StartedSystemdProcess,
    stop_started_systemd_service,
    systemd_service_is_running,
)
from core.tasks.software_update_result import write_software_update_result
from core.timing.constants import (
    CONTROL_TIMEOUT_SEC,
    LONG_IDLE_TIMEOUT_SEC,
    LONG_REQUEST_TIMEOUT_SEC,
    MODERATE_DELAY_SEC,
)
from core.timing.sleep import sleep_seconds

if TYPE_CHECKING:
    from app.updater.dependencies import SoftwareUpdateServiceDependencies
    from core.logging.protocols import LoggerProtocol
    from core.system.process_launcher import ManagedProcess

__all__ = (
    "UpdateActivationCandidate",
    "start_update_activation",
    "wait_for_update_activation",
    "supervise_update_activation",
)


@dataclass(frozen=True, slots=True)
class UpdateActivationCandidate:
    pending: UpdateActivationIdentity
    runtime: ManagedProcess | StartedSystemdProcess | None
    expected: RuntimeInstanceRecord | None


def _candidate_is_running(runtime: ManagedProcess | StartedSystemdProcess) -> bool:
    if isinstance(runtime, StartedSystemdProcess):
        return systemd_service_is_running(runtime)
    return poll_process_exit_without_reaping(runtime) is None


def _stop_candidate(runtime: ManagedProcess | StartedSystemdProcess, *, platform_name: str) -> None:
    if isinstance(runtime, StartedSystemdProcess):
        stop_started_systemd_service(runtime)
    else:
        terminate_process_and_wait(
            runtime,
            timeout_sec=CONTROL_TIMEOUT_SEC,
            process_group=platform_name != "Windows",
        )


def _has_committed_receipt(
    pending: UpdateActivationIdentity, expected: RuntimeInstanceRecord
) -> bool:
    try:
        receipt = read_runtime_instance_record(activation_receipt_path(pending))
    except FileNotFoundError:
        return False
    if not runtime_record_matches_process_tree(receipt, expected):
        raise StateError("Activation receipt does not identify the expected candidate process.")
    return True


def start_update_activation(
    pending: UpdateActivationIdentity,
    *,
    platform_name: str,
    main_py_path: str | None,
    logger: LoggerProtocol,
) -> UpdateActivationCandidate:
    with acquire_interprocess_lock(
        activation_commit_lock_path(pending.paths.base_path), timeout_sec=CONTROL_TIMEOUT_SEC
    ):
        if find_pending_update_activation(pending.paths.base_path) != pending:
            raise StateError("Pending update activation changed before candidate startup.")
        validate_transaction_markers(pending.paths.transaction_path)
        if os.path.exists(marker_path(pending.paths.transaction_path, ACTIVATION_FAILED_MARKER)):
            raise StateError("Candidate activation failed; restore the update before startup.")
        if os.path.lexists(activation_process_path(pending.paths)):
            raise StateError("An earlier candidate requires recovery before another startup.")
        runtime = start_soai(
            logger=logger,
            platform_name=platform_name,
            base_path=pending.paths.base_path,
            main_py_path=main_py_path,
            config_path=pending.config_path,
        )
        expected = None
        candidate_created = False
        try:
            if runtime is not None and _candidate_is_running(runtime):
                try:
                    expected = create_runtime_instance_record(
                        pid=runtime.pid,
                        base_dir=pending.paths.base_path,
                        edition=pending.edition,
                    )
                except StateError:
                    if _candidate_is_running(runtime):
                        raise
            candidate = UpdateActivationCandidate(pending, runtime, expected)
            candidate_created = True
        finally:
            if not candidate_created and runtime is not None:
                _stop_candidate(runtime, platform_name=platform_name)
    return candidate


def wait_for_update_activation(
    candidate: UpdateActivationCandidate, *, logger: LoggerProtocol
) -> bool:
    pending = candidate.pending
    runtime = candidate.runtime
    expected = candidate.expected
    if runtime is not None and expected is not None:
        deadline = deadline_after(LONG_IDLE_TIMEOUT_SEC)
        while not deadline.expired():
            if _has_committed_receipt(pending, expected):
                break
            if not _candidate_is_running(runtime):
                break
            sleep_seconds(MODERATE_DELAY_SEC)
    with acquire_interprocess_lock(
        activation_commit_lock_path(pending.paths.base_path), timeout_sec=LONG_REQUEST_TIMEOUT_SEC
    ):
        if expected is not None and _has_committed_receipt(pending, expected):
            return True
        validate_transaction_markers(pending.paths.transaction_path)
        if os.path.isfile(marker_path(pending.paths.transaction_path, SUCCESS_COMPLETE_MARKER)):
            if expected is None or not runtime_record_matches_process_tree(
                read_runtime_instance_record(activation_process_path(pending.paths)), expected
            ):
                raise StateError("Committed activation does not identify the expected candidate.")
            logger.warning("Candidate activation committed; result publication requires recovery.")
            return True
        write_marker(pending.paths.transaction_path, ACTIVATION_FAILED_MARKER)
    return False


def supervise_update_activation(deps: SoftwareUpdateServiceDependencies) -> bool:
    pending = find_pending_update_activation(deps.base_path)
    if pending is None:
        raise StateError("Installed update is missing pending activation evidence.")
    candidate = start_update_activation(
        pending,
        platform_name=deps.platform_name,
        main_py_path=deps.main_py_path,
        logger=deps.logger,
    )
    activated = False
    try:
        activated = wait_for_update_activation(candidate, logger=deps.logger)
    finally:
        if not activated and candidate.runtime is not None:
            _stop_candidate(candidate.runtime, platform_name=deps.platform_name)
    if activated:
        return True
    expected = candidate.expected
    with acquire_interprocess_lock(
        activation_commit_lock_path(deps.base_path), timeout_sec=CONTROL_TIMEOUT_SEC
    ):
        process_path = activation_process_path(pending.paths)
        if (
            os.path.lexists(process_path)
            and read_verified_runtime_instance_record(
                process_path,
                base_dir=deps.base_path,
                expected_edition=pending.edition,
            )
            is not None
        ):
            raise StateError(
                "A candidate remains running; rollback requires verified process exit."
            )
        if not wait_for_instance_lock_release(logger=deps.logger, base_path=deps.base_path):
            raise StateError("Candidate instance lock remains held; rollback was not attempted.")
    if not finalize_update_transaction(
        transaction=AppliedUpdateTransaction(deps.base_path, pending.paths.transaction_path),
        update_success=False,
        logger=deps.logger,
    ):
        raise StateError("Candidate failed activation and rollback requires repair.")
    if expected is not None and _has_committed_receipt(pending, expected):
        return True
    write_software_update_result(
        deps.base_path,
        task_id=pending.task_id,
        from_version=pending.from_version,
        to_version=pending.to_version,
        status="failed",
        message="The candidate did not complete startup. The previous installation was restored.",
    )
    return False
