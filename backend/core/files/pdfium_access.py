"""SoAI - Serialize native PDFium document operations [backend/core/files/pdfium_access.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
from collections.abc import Callable, Generator
from contextlib import contextmanager

from core.bootstrap.lock import acquire_interprocess_lock
from core.bootstrap.runtime_directories import LOCKS_PATH_ENV, resolve_runtime_directory_path
from core.meta.paths import get_repo_root, join_data_abs

__all__ = ("exclusive_pdfium_access",)


@contextmanager
def exclusive_pdfium_access(
    *, timeout_seconds: float, check_cancelled: Callable[[], None] | None = None
) -> Generator[None]:
    repo_root = get_repo_root()
    directory = resolve_runtime_directory_path(
        repo_root, LOCKS_PATH_ENV, join_data_abs(repo_root, "state", "locks")
    )
    with acquire_interprocess_lock(
        os.path.join(directory, "soai.pdfium.lock"),
        timeout_sec=timeout_seconds,
        check_cancelled=check_cancelled,
    ):
        yield
