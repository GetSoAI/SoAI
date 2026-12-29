"""SoAI - Required major-release bridges for software upgrades [backend/core/meta/software_upgrade_support.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.errors.exceptions import ValidationError
from core.meta.software_upgrade_window import (
    OLDEST_SOFTWARE_UPGRADE_SOURCE,
    minimum_source_release,
)
from core.meta.versioning import parse_semantic_version

__all__ = (
    "SOFTWARE_UPGRADE_BRIDGE_REQUIRED_CODE",
    "minimum_software_upgrade_source",
    "require_software_upgrade_baseline",
)

SOFTWARE_UPGRADE_BRIDGE_REQUIRED_CODE = "software_upgrade_bridge_required"


def minimum_software_upgrade_source(target_version: str) -> str:
    target = parse_semantic_version(target_version)
    if target < parse_semantic_version(OLDEST_SOFTWARE_UPGRADE_SOURCE):
        raise ValidationError("Software upgrade targets must be SoAI 1.1.0 or newer.")
    return minimum_source_release(target.major, target.minor, target.micro)


def require_software_upgrade_baseline(source_version: str, target_version: str) -> None:
    source = parse_semantic_version(source_version)
    minimum_version = minimum_software_upgrade_source(target_version)
    if source >= parse_semantic_version(minimum_version):
        return
    bridge_version = (
        OLDEST_SOFTWARE_UPGRADE_SOURCE
        if source < parse_semantic_version(OLDEST_SOFTWARE_UPGRADE_SOURCE)
        else f"{source.major + 1}.0.0"
    )
    message = (
        f"SoAI {source_version} cannot update directly to {target_version}. "
        f"Install SoAI {bridge_version} first, then retry the update. "
        "Keep the existing installation and its data."
    )
    error = ValidationError(message)
    error.code = SOFTWARE_UPGRADE_BRIDGE_REQUIRED_CODE
    error.public_message = message
    error.public_details = {
        "source_version": source_version,
        "target_version": target_version,
        "bridge_version": bridge_version,
    }
    raise error
