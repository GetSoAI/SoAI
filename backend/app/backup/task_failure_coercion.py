"""SoAI - Typed cause of a failed backup task [backend/app/backup/task_failure_coercion.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.errors.exception_coercion import coerce_to_soai_error
from core.errors.exceptions import SoAIError
from core.filesystem.operation_errors import build_filesystem_operation_error

__all__ = ("coerce_backup_task_failure",)


def coerce_backup_task_failure(exception: BaseException) -> SoAIError:
    if isinstance(exception, OSError) and not isinstance(exception, TimeoutError):
        return build_filesystem_operation_error(exception)
    return coerce_to_soai_error(exception)
