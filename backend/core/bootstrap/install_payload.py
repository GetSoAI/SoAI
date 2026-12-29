"""SoAI - Managed install payload copy operations [backend/core/bootstrap/install_payload.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.bootstrap.install_filesystem import unlink_if_exists
from core.errors.exceptions import ValidationError
from core.files.file_identity import FileIdentity
from core.files.path_policy import is_path_inside_directory
from core.filesystem.atomic_writes import (
    atomic_create_text_content_exclusive,
    atomic_write_text_content,
)
from core.filesystem.open_files import (
    read_regular_file_no_symlink,
    read_regular_file_snapshot_no_symlink,
)
from core.serialization.json import serialize_json_pretty_sorted_strict
from core.serialization.json_parsing import parse_json_value
from core.timing.formatting import utc_now_log_format
from core.types.json import JSONValue

if TYPE_CHECKING:
    from core.hardware.protocols_storage import StorageManagerProtocol

__all__ = (
    "INSTALL_MANIFEST_FILENAME",
    "InstallationSourceIdentity",
    "read_installation_source_identity",
    "validate_installation_source_target",
    "MANAGED_DOCUMENT_ENTRIES",
    "MANAGED_ROOT_ENTRIES",
    "managed_root_entries",
    "validate_existing_install_edition",
    "write_install_manifest",
    "write_installation_in_progress_marker",
    "ensure_installation_in_progress_marker",
    "remove_installation_in_progress_marker",
)

INSTALL_MANIFEST_FILENAME = ".soai_install_manifest.json"

MANAGED_DOCUMENT_ENTRIES: tuple[str, ...] = (
    "CHANGE_DATES.md",
    "COMMERCIAL_LICENSING_AVAILABILITY.md",
    "COMMERCIAL_LICENSE.md",
    "COMMERCIAL_SUPPORT_TERMS.md",
    "LICENSE.md",
    "README.md",
    "NOTICE",
    "LICENSING.md",
    "PRIVACY.md",
    "ORGANIZATION_EVALUATION_TERMS.md",
    "DOCUMENTATION.md",
    "SECURITY.md",
    "RELEASE_NOTES.md",
    "requirements.txt",
)
MANAGED_ROOT_ENTRIES: tuple[str, ...] = (
    "CHANGE-DATES.md",
    "COMMERCIAL-LICENSE.md",
    "COMMERCIAL-LICENSING-AVAILABILITY.md",
    "COMMERCIAL-SUPPORT-TERMS.md",
    "ORGANIZATION-EVALUATION-TERMS.md",
    "install-soai-from-release.bat",
    "install-soai-from-release.command",
    "install-soai-from-release.sh",
    "install-soai-linux.sh",
    "install-soai-macos.command",
    "install-soai-windows.ps1",
    "uninstall-soai-linux.sh",
    "backend",
    "frontend",
    "plugins",
    "licenses",
    "docs",
    "VERSION",
    "release-info-v1.json",
    *MANAGED_DOCUMENT_ENTRIES,
    "install_soai_macos.command",
    "install_soai_windows.ps1",
    "install_soai_linux.sh",
    "soai.sh",
    "soai.command",
    "soai.exe",
    "soai.exe.config",
    "soai-app.ico",
    "Microsoft.Web.WebView2.Core.dll",
    "Microsoft.Web.WebView2.WinForms.dll",
    "WebView2Loader.dll",
    "msvcp140.dll",
    "msvcp140_1.dll",
    "msvcp140_2.dll",
    "msvcp140_atomic_wait.dll",
    "msvcp140_codecvt_ids.dll",
    "vcruntime140.dll",
    "vcruntime140_1.dll",
    "python",
    "runtime-assets",
    "installer-support",
    "install_soai_from_release.sh",
    "install_soai_from_release.command",
    "install_soai_from_release.bat",
    "uninstall_soai_linux.sh",
)


def managed_root_entries(edition: str) -> tuple[str, ...]:
    entries = MANAGED_ROOT_ENTRIES
    if sys.platform == "darwin":
        entries = (*entries, "uninstall_soai_macos.command")
    if edition == "soai-core":
        return entries
    if edition == "soai-os":
        return (*entries, "soai_os")
    raise ValueError("Edition must be soai-core or soai-os.")


def validate_existing_install_edition(target: str, edition: str) -> None:
    manifest_path = os.path.join(target, INSTALL_MANIFEST_FILENAME)
    if not os.path.exists(manifest_path):
        if os.path.isdir(os.path.join(target, "soai_os")) and edition != "soai-os":
            raise ValidationError("Existing SoAI OS target does not match update edition.")
        return
    payload = parse_json_value(
        read_regular_file_no_symlink(manifest_path, max_bytes=64 * 1024),
        field="existing SoAI install manifest",
        strict_utf8=True,
        reject_duplicate_keys=True,
    )
    if (
        not isinstance(payload, dict)
        or payload.get("schema_version") != 1
        or payload.get("product") != "SoAI"
        or payload.get("edition") not in {"soai-core", "soai-os"}
    ):
        raise ValidationError("Existing SoAI install manifest is invalid.")
    if payload["edition"] != edition:
        raise ValidationError("Existing SoAI install edition does not match update edition.")


def write_install_manifest(
    target: str,
    source: str,
    *,
    reservation_provider: StorageManagerProtocol,
    edition: str,
    product_version: str,
    core_version: str,
) -> None:
    manifest_path = os.path.join(target, INSTALL_MANIFEST_FILENAME)
    payload: dict[str, JSONValue] = {
        "schema_version": 1,
        "edition": edition,
        "product": "SoAI",
        "version": product_version,
        "core_version": core_version,
        "installed_at": utc_now_log_format(),
        "source": source,
        "target": target,
    }
    manifest_text = f"{serialize_json_pretty_sorted_strict(payload, ensure_ascii=False)}\n"
    manifest_bytes = manifest_text.encode("utf-8")
    with (
        reservation_provider.reserve_disk_space(
            path=manifest_path,
            required_bytes=len(manifest_bytes),
            operation="core.bootstrap.install_payload.write_manifest",
            details={"manifest_path": manifest_path},
        ) as reservation,
        reservation.claim_write_bytes(len(manifest_bytes)) as claim,
    ):
        atomic_write_text_content(
            manifest_path,
            manifest_text,
            encoding="utf-8",
            errors="strict",
            fsync=True,
            fsync_parent_directory=True,
        )
        claim.commit()


def write_installation_in_progress_marker(
    target_root: str,
    *,
    reservation_provider: StorageManagerProtocol,
) -> None:
    marker_path = os.path.join(target_root, ".soai_install_in_progress")
    marker_text = "installing\n"
    marker_bytes = marker_text.encode("utf-8")
    with (
        reservation_provider.reserve_disk_space(
            path=marker_path,
            required_bytes=len(marker_bytes),
            operation="core.bootstrap.install_windows.write_in_progress_marker",
            details={"marker_path": marker_path},
        ) as reservation,
        reservation.claim_write_bytes(len(marker_bytes)) as claim,
    ):
        ensure_installation_in_progress_marker(target_root)
        claim.commit()


def remove_installation_in_progress_marker(target_root: str) -> None:
    unlink_if_exists(os.path.join(target_root, ".soai_install_in_progress"))


@dataclass(frozen=True, slots=True)
class InstallationSourceIdentity:
    version: str
    version_file: FileIdentity
    release_metadata: tuple[bytes, FileIdentity] | None


def read_installation_source_identity(source: str) -> InstallationSourceIdentity:
    contents, version_file = read_regular_file_snapshot_no_symlink(
        os.path.join(source, "VERSION"), max_bytes=256
    )
    try:
        version = contents.decode("utf-8", errors="strict").strip()
    except UnicodeError as exception:
        raise ValidationError("SoAI Core VERSION is invalid.") from exception
    if not version or any(character.isspace() for character in version):
        raise ValidationError("SoAI Core VERSION is invalid.")
    metadata_path = os.path.join(source, "release-info-v1.json")
    metadata = (
        read_regular_file_snapshot_no_symlink(metadata_path, max_bytes=65536)
        if os.path.lexists(metadata_path)
        else None
    )
    return InstallationSourceIdentity(version, version_file, metadata)


def validate_installation_source_target(source: str, target: str) -> bool:
    source_path = os.path.normcase(os.path.realpath(source))
    target_path = os.path.normcase(os.path.realpath(target))
    if source_path == target_path:
        return True
    if is_path_inside_directory(source_path, target_path) or is_path_inside_directory(
        target_path, source_path
    ):
        raise ValidationError("Source and target installations must not contain each other.")
    return False


def ensure_installation_in_progress_marker(target_root: str) -> None:
    marker_path = os.path.join(target_root, ".soai_install_in_progress")
    try:
        atomic_create_text_content_exclusive(
            marker_path, "installing\n", fsync=True, fsync_parent_directory=True, file_mode=0o600
        )
    except FileExistsError:
        read_regular_file_no_symlink(marker_path, max_bytes=1024)
