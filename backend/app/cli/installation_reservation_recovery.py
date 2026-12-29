"""SoAI - Verified POSIX reservation recovery CLI boundary [backend/app/cli/installation_reservation_recovery.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import argparse
import time

from core.bootstrap.install_lock_recovery import recover_posix_startup_install_locks
from core.bootstrap.launch_console import emit
from core.errors.exceptions import ConflictError, SoAIError
from core.filesystem.operation_errors import build_filesystem_operation_error
from core.timing.constants import CONTROL_TIMEOUT_SEC, SHORT_POLL_INTERVAL_SEC
from core.timing.sleep import sleep_seconds

__all__ = ("main",)


def main() -> int:
    argument_parser = argparse.ArgumentParser(
        description="Recover verified abandoned POSIX startup reservations."
    )
    argument_parser.add_argument("--base-path", required=True)
    parsed_arguments = argument_parser.parse_args()
    deadline = time.monotonic() + CONTROL_TIMEOUT_SEC
    waiting = False
    failure: OSError | SoAIError | None = None
    try:
        while True:
            try:
                recover_posix_startup_install_locks(parsed_arguments.base_path)
            except ConflictError as exception:
                if time.monotonic() < deadline:
                    if not waiting:
                        emit(
                            "INFO",
                            "Launcher reservation publication or release may be in progress; waiting.",
                        )
                        waiting = True
                    sleep_seconds(SHORT_POLL_INTERVAL_SEC)
                    continue
                failure = exception
            except (OSError, SoAIError) as exception:
                failure = exception
            break
    except KeyboardInterrupt:
        emit("INFO", "Reservation recovery was cancelled; ownership evidence was preserved.")
        return 130
    if failure is None:
        return 0
    if isinstance(failure, ConflictError):
        emit(
            "ERROR",
            "Launcher reservation ownership remains incomplete after the publication/release deadline. Wait for the active operation to finish and retry; if it was interrupted, preserve the evidence and use installer repair.",
        )
        return 1
    message = (
        build_filesystem_operation_error(failure).message
        if isinstance(failure, OSError)
        else failure.public_message or failure.message
    )
    emit(
        "ERROR",
        f"Reservation recovery failed: {message} Preserve the evidence and repair ownership before retrying.",
    )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
