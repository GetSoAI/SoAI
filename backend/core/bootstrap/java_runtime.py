"""SoAI - Managed Java runtime bootstrap [backend/core/bootstrap/java_runtime.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
from collections.abc import Callable
from tempfile import TemporaryDirectory

from core.bootstrap.disk_reservation_provider import (
    create_bootstrap_disk_reservation_provider,
)
from core.bootstrap.files import write_text_file_atomic
from core.bootstrap.java_runtime_archive import find_java_binary, require_java_runtime_layout
from core.bootstrap.java_runtime_assets import (
    JAVA_RUNTIME_PROVIDER,
    JAVA_RUNTIME_RELEASE,
    JAVA_RUNTIME_RELEASE_DIR,
    JavaRuntimeAsset,
    get_java_runtime_assets,
)
from core.bootstrap.launcher_config import is_offline_mode_enabled
from core.bootstrap.lock import acquire_interprocess_lock
from core.bootstrap.managed_archive_extraction import (
    detect_managed_asset_platform_id,
)
from core.bootstrap.managed_asset_installation import install_managed_asset_archive
from core.bootstrap.managed_install_marker import read_managed_install_marker
from core.bootstrap.runtime_directory_publication import (
    publish_runtime_directory,
    recover_runtime_directory_publication,
)
from core.errors.exceptions import StateError
from core.files.path_policy import ensure_path_within_base, is_path_within_base
from core.meta.paths import join_data_abs
from core.serialization.json import serialize_json_pretty_sorted_strict

__all__ = (
    "ensure_java_runtime_installed",
    "java_runtime_installation_directory",
    "is_java_runtime_installed",
)


def _compute_state_dir(repo_root_path: str) -> str:
    return join_data_abs(repo_root_path, "state")


def _compute_install_base(repo_root_path: str) -> str:
    install_name = f"{JAVA_RUNTIME_PROVIDER}-{JAVA_RUNTIME_RELEASE_DIR}"
    return os.path.join(_compute_state_dir(repo_root_path), "java", install_name)


def _compute_lock_path(repo_root_path: str) -> str:
    return os.path.join(_compute_state_dir(repo_root_path), "locks", "soai.java_runtime.lock")


def _detect_java_platform_id() -> str:
    assets = get_java_runtime_assets()
    return detect_managed_asset_platform_id(
        managed_asset="Java runtime",
        supported_platform_ids=assets.keys(),
    )


def java_runtime_installation_directory(repo_root_path: str) -> str:
    return os.path.join(_compute_install_base(repo_root_path), _detect_java_platform_id())


def is_java_runtime_installed(repo_root_path: str) -> bool:
    platform_id = _detect_java_platform_id()
    asset = get_java_runtime_assets().get(platform_id)
    if asset is None:
        return False
    install_dir = java_runtime_installation_directory(repo_root_path)
    try:
        _require_java_generation(install_dir, install_dir, platform_id, asset)
    except (OSError, StateError, ValueError):
        return False
    return True


def _require_java_generation(
    directory: str,
    final_directory: str,
    platform_id: str,
    asset: JavaRuntimeAsset,
) -> tuple[str, str]:
    marker = read_managed_install_marker(
        os.path.join(directory, "install.json"), field="managed Java runtime install marker"
    )
    if marker is None or set(marker) != {
        "provider",
        "release",
        "platform_id",
        "archive_url",
        "archive_sha256",
        "java_home",
        "java_bin",
    }:
        raise StateError(
            "Managed Java install marker is missing required identity and path fields."
        )
    if (
        marker["provider"] != JAVA_RUNTIME_PROVIDER
        or marker["release"] != JAVA_RUNTIME_RELEASE
        or marker["platform_id"] != platform_id
        or marker["archive_url"] != asset.url
        or marker["archive_sha256"] != asset.sha256
    ):
        raise StateError("Managed Java install marker does not match its selected pin.")
    return _require_java_generation_layout(directory, final_directory, platform_id, marker)


def _require_java_generation_layout(
    directory: str,
    final_directory: str,
    platform_id: str,
    marker: dict[str, str],
) -> tuple[str, str]:
    if marker["provider"] != JAVA_RUNTIME_PROVIDER or marker["platform_id"] != platform_id:
        raise StateError("Managed Java install marker provider or platform is invalid.")
    if not marker["archive_url"].startswith("https://cdn.azul.com/zulu/bin/"):
        raise StateError("Managed Java install marker archive source is invalid.")
    archive_sha256 = marker["archive_sha256"]
    if len(archive_sha256) != 64 or any(
        character not in "0123456789abcdef" for character in archive_sha256
    ):
        raise StateError("Managed Java install marker archive digest is invalid.")
    release_parts = _java_release_parts(marker["release"])
    if release_parts[0] != 17:
        raise StateError("Managed Java install marker release is unsupported.")
    final_home = marker["java_home"]
    if not os.path.isabs(final_home) or not is_path_within_base(
        os.path.join(final_directory, "runtime"), final_home
    ):
        raise StateError("Managed Java home is outside its installation.")
    java_home = os.path.join(directory, os.path.relpath(final_home, final_directory))
    ensure_path_within_base(
        os.path.join(directory, "runtime"),
        java_home,
        description="Managed Java home",
        error_cls=StateError,
    )
    java_bin = require_java_runtime_layout(
        java_home, platform_id=platform_id, release=marker["release"]
    )
    final_binary = os.path.abspath(
        os.path.join(final_directory, os.path.relpath(java_bin, directory))
    )
    if os.path.normcase(marker["java_bin"]) != os.path.normcase(final_binary):
        raise StateError("Managed Java binary is inconsistent with its installed home.")
    return final_home, final_binary


def _java_release_parts(release: str) -> tuple[int, int, int, int]:
    try:
        version, build_text = release.split("+", maxsplit=1)
        major_text, minor_text, patch_text = version.split(".", maxsplit=2)
        parts = (int(major_text), int(minor_text), int(patch_text), int(build_text))
    except (AttributeError, TypeError, ValueError) as exception:
        raise StateError("Managed Java runtime release metadata is invalid.") from exception
    if any(part < 0 for part in parts):
        raise StateError("Managed Java runtime release metadata is invalid.")
    return parts


def _require_retained_java_generation(
    directory: str,
    install_directory: str,
    platform_id: str,
    validate_retained_directory: Callable[[str, str], None] | None,
) -> tuple[str, str]:
    marker = read_managed_install_marker(
        os.path.join(directory, "install.json"), field="retained managed Java runtime marker"
    )
    if marker is None or set(marker) != {
        "provider",
        "release",
        "platform_id",
        "archive_url",
        "archive_sha256",
        "java_home",
        "java_bin",
    }:
        raise StateError("Retained Java runtime identity is missing or invalid.")
    paths = _require_java_generation_layout(directory, install_directory, platform_id, marker)
    if _java_release_parts(marker["release"]) > _java_release_parts(JAVA_RUNTIME_RELEASE):
        raise StateError("Retained Java runtime metadata describes a future release.")
    if validate_retained_directory is None:
        raise StateError("Retained Java runtime has no trusted update inventory identity.")
    validate_retained_directory(directory, install_directory)
    return paths


def ensure_java_runtime_installed(
    repo_root_path: str,
    *,
    retain_backup_for: Callable[[str], bool] | None = None,
    validate_retained_directory: Callable[[str, str], None] | None = None,
) -> tuple[str, str]:
    base = _compute_install_base(repo_root_path)
    platform_id = _detect_java_platform_id()
    asset = get_java_runtime_assets().get(platform_id)
    if asset is None:
        raise StateError(f"No managed Java runtime asset found for platform: {platform_id}")
    install_dir = os.path.join(base, platform_id)
    retain_backup = retain_backup_for(install_dir) if retain_backup_for is not None else False
    os.makedirs(base, exist_ok=True)

    def validate_generation(directory: str) -> None:
        _require_java_generation(directory, install_dir, platform_id, asset)

    def validate_retained_generation(directory: str) -> None:
        try:
            validate_generation(directory)
        except (OSError, StateError, ValueError):
            _require_retained_java_generation(
                directory,
                install_dir,
                platform_id,
                validate_retained_directory,
            )

    with acquire_interprocess_lock(_compute_lock_path(repo_root_path), timeout_sec=1800.0):
        recover_runtime_directory_publication(
            install_dir,
            validate_generation,
            validate_retained_directory=validate_retained_generation,
            retain_backup=retain_backup,
        )
        try:
            existing = _require_java_generation(install_dir, install_dir, platform_id, asset)
        except (OSError, StateError, ValueError):
            existing = None
        if existing is not None:
            return existing
        if is_offline_mode_enabled(repo_root_path):
            raise StateError(
                "SYSTEM.RUNTIME.STAY_OFFLINE is enabled but the managed Java runtime is missing or invalid. Run once online to bootstrap it, or disable SYSTEM.RUNTIME.STAY_OFFLINE in config.yaml.",
            )
        reservation_provider = create_bootstrap_disk_reservation_provider(repo_root_path)
        with TemporaryDirectory(prefix=".java-install-", dir=base) as work:
            staging = os.path.join(work, "install")
            extracted_root = install_managed_asset_archive(
                install_dir=staging,
                managed_asset="Java runtime",
                download_url=asset.url,
                expected_sha256=asset.sha256,
                user_agent="SoAI/managed-java",
                archive_format=asset.archive_format,
                reservation_provider=reservation_provider,
            )
            staged_binary = find_java_binary(extracted_root)
            staged_home = os.path.abspath(os.path.dirname(os.path.dirname(staged_binary)))
            ensure_path_within_base(
                extracted_root,
                staged_home,
                description="Managed Java archive home",
                error_cls=StateError,
            )
            java_home = os.path.abspath(
                os.path.join(install_dir, os.path.relpath(staged_home, staging))
            )
            java_bin = os.path.abspath(
                os.path.join(install_dir, os.path.relpath(staged_binary, staging))
            )
            payload = {
                "provider": JAVA_RUNTIME_PROVIDER,
                "release": JAVA_RUNTIME_RELEASE,
                "platform_id": platform_id,
                "archive_url": asset.url,
                "archive_sha256": asset.sha256,
                "java_home": java_home,
                "java_bin": java_bin,
            }
            marker_path = os.path.join(staging, "install.json")
            marker_text = f"{serialize_json_pretty_sorted_strict(payload)}\n"
            marker_size = len(marker_text.encode("utf-8"))
            with reservation_provider.reserve_disk_space(
                path=marker_path,
                required_bytes=marker_size,
                operation="core.bootstrap.java_runtime.write_marker",
                details={"marker_path": marker_path},
            ) as reservation:
                with reservation.claim_write_bytes(marker_size) as claim:
                    write_text_file_atomic(marker_path, marker_text)
                    claim.commit()
            publish_runtime_directory(
                staging,
                install_dir,
                validate_generation,
                validate_retained_directory=validate_retained_generation,
                retain_backup=retain_backup,
            )
        return java_home, java_bin
