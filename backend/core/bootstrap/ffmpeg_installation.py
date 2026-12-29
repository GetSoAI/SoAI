"""SoAI - Windows FFmpeg asset installation and recovery [backend/core/bootstrap/ffmpeg_installation.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
from collections.abc import Callable
from functools import cache
from tempfile import TemporaryDirectory

from core.bootstrap.disk_reservation_provider import create_bootstrap_disk_reservation_provider
from core.bootstrap.ffmpeg_runtime import (
    managed_windows_media_executable,
    verify_windows_ffmpeg_runtime,
    windows_ffmpeg_archive_name,
    windows_ffmpeg_installation_directory,
)
from core.bootstrap.lock import acquire_interprocess_lock
from core.bootstrap.managed_asset_installation import install_managed_asset_archive
from core.bootstrap.packaged_asset_paths import resolve_packaged_asset
from core.bootstrap.runtime_directory_publication import (
    publish_runtime_directory,
    recover_runtime_directory_publication,
)
from core.errors.exception_logging import log_handled_exception
from core.errors.exceptions import StateError
from core.filesystem.open_files import open_text
from core.logging.trace import get_logger
from core.meta.paths import join_data_abs
from core.serialization.sha256_hexdigest import is_canonical_sha256_hexdigest

__all__ = (
    "FFMPEG_WINDOWS_ASSET_DIRECTORY",
    "ensure_windows_ffmpeg_runtime",
    "windows_ffmpeg_archive_sha256",
)

LOGGER_NAME = "SoAI.core.bootstrap.ffmpeg_installation"
OPERATION_VERIFY_RUNTIME = "core.bootstrap.ffmpeg_runtime.verify_installed_runtime"
FFMPEG_WINDOWS_ASSET_DIRECTORY = ("runtime-assets", "ffmpeg", "windows-x64")


@cache
def windows_ffmpeg_archive_sha256() -> str:
    checksum_path = os.path.join(os.path.dirname(__file__), "ffmpeg_windows.sha256")
    with open_text(checksum_path, encoding="ascii") as checksum_file:
        digest = checksum_file.read(65).strip()
    if not is_canonical_sha256_hexdigest(digest):
        raise StateError("The managed FFmpeg asset checksum is invalid.")
    return digest


def ensure_windows_ffmpeg_runtime(
    repo_root_path: str,
    *,
    retain_backup_for: Callable[[str], bool] | None = None,
    validate_retained_directory: Callable[[str, str], None] | None = None,
) -> None:
    managed_windows_media_executable.cache_clear()
    install_directory = windows_ffmpeg_installation_directory(repo_root_path)
    retain_backup = retain_backup_for(install_directory) if retain_backup_for is not None else False

    def validate_retained_generation(directory: str) -> None:
        verify_windows_ffmpeg_runtime(directory)
        if validate_retained_directory is not None:
            validate_retained_directory(directory, install_directory)

    parent = os.path.dirname(install_directory)
    lock_path = join_data_abs(repo_root_path, "state", "locks", "soai.ffmpeg_runtime.lock")
    os.makedirs(parent, exist_ok=True)
    with acquire_interprocess_lock(lock_path, timeout_sec=300):
        recover_runtime_directory_publication(
            install_directory,
            verify_windows_ffmpeg_runtime,
            validate_retained_directory=validate_retained_generation,
            retain_backup=retain_backup,
        )
        try:
            verify_windows_ffmpeg_runtime(install_directory)
        except (OSError, StateError, ValueError) as exception:
            log_handled_exception(
                get_logger(LOGGER_NAME),
                exception,
                message="Managed FFmpeg needs installation or repair (non-critical).",
                operation=OPERATION_VERIFY_RUNTIME,
                level="debug",
            )
        else:
            return
        packaged_archive = resolve_packaged_asset(
            repo_root_path,
            selected_directory=FFMPEG_WINDOWS_ASSET_DIRECTORY,
            filename=windows_ffmpeg_archive_name(),
            managed_asset="FFmpeg",
        )
        with TemporaryDirectory(prefix=".ffmpeg-staging-", dir=parent) as work:
            staging = os.path.join(work, "install")
            install_managed_asset_archive(
                install_dir=staging,
                managed_asset="FFmpeg",
                download_url=None,
                expected_sha256=windows_ffmpeg_archive_sha256(),
                user_agent="SoAI/managed-ffmpeg",
                archive_format="zip",
                reservation_provider=create_bootstrap_disk_reservation_provider(repo_root_path),
                packaged_archive_path=packaged_archive,
            )
            publish_runtime_directory(
                staging,
                install_directory,
                verify_windows_ffmpeg_runtime,
                validate_retained_directory=validate_retained_generation,
                retain_backup=retain_backup,
            )
