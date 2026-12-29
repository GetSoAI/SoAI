"""SoAI - CLI instance control PID helpers [backend/app/cli/instance_control_pid.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import logging

import psutil

from core.bootstrap.runtime_record_path import resolve_runtime_record_path
from core.errors.exceptions import SoAIError, StateError
from core.runtime.instance_record import read_verified_runtime_instance_record
from core.runtime.process_identity_signals import read_process_create_time_ns

__all__ = (
    "read_running_pid",
    "read_running_process",
    "resolve_pid_file_path",
)


def resolve_pid_file_path(base_dir: str, logger: logging.Logger) -> str:
    return resolve_runtime_record_path(base_dir, logger=logger)


def read_running_pid(
    base_dir: str,
    logger: logging.Logger,
    *,
    expected_edition: str,
) -> int | None:
    process = read_running_process(base_dir, logger, expected_edition=expected_edition)
    return process.pid if process is not None else None


def read_running_process(
    base_dir: str,
    logger: logging.Logger,
    *,
    expected_edition: str,
    require_verifiable_identity: bool = False,
) -> psutil.Process | None:
    pid_file_path = resolve_pid_file_path(base_dir, logger)
    try:
        record = read_verified_runtime_instance_record(
            pid_file_path,
            base_dir=base_dir,
            expected_edition=expected_edition,
        )
        if record is None:
            return None
        process = psutil.Process(record.pid)
        if read_process_create_time_ns(process) != record.process_create_time_ns:
            if require_verifiable_identity:
                raise StateError("The runtime process changed during identity verification.")
            return None
        if not process.is_running():
            return None
    except psutil.NoSuchProcess:
        return None
    except (OSError, SoAIError, psutil.Error) as exception:
        if require_verifiable_identity:
            raise
        logger.error(
            "Runtime instance identity is unavailable for %s control: %s.",
            expected_edition,
            type(exception).__name__,
        )
        return None
    return process
