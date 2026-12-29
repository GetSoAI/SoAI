"""SoAI - Approved Windows guest platform resources [backend/plugins/manager/windows_guest_manifest.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from importlib.resources import files
from typing import Literal

from core.errors.exceptions import SecurityError, StateError
from core.serialization.json_parsing import parse_json_dict
from core.serialization.sha256_hexdigest import require_canonical_sha256_hexdigest
from core.types.json import JSONDict
from core.validation.strict_numbers import require_positive_int_strict
from plugins.manager.windows_guest_dependencies import artifact_path

__all__ = ("GuestArtifact", "GuestPlatform", "guest_platform")

_FIELDS = frozenset(
    {
        "rootfs_url",
        "rootfs_sha256",
        "rootfs_bytes",
        "installed_bytes",
        "wsl_url",
        "wsl_sha256",
        "wsl_bytes",
        "wsl_workspace_bytes",
    }
)


@dataclass(frozen=True, slots=True)
class GuestArtifact:
    url: str
    digest: str
    archive_bytes: int
    installed_bytes: int

    @property
    def required_bytes(self) -> int:
        return self.archive_bytes + self.installed_bytes


@dataclass(frozen=True, slots=True)
class GuestPlatform:
    filesystem: GuestArtifact
    installer: GuestArtifact


def _guest_artifact(manifest: JSONDict, source: Literal["rootfs", "wsl"]) -> GuestArtifact:
    url = manifest[f"{source}_url"]
    digest = manifest[f"{source}_sha256"]
    if not isinstance(url, str) or not isinstance(digest, str):
        raise SecurityError("Invalid Windows guest artifact source.")
    artifact_path(url)
    return GuestArtifact(
        url,
        require_canonical_sha256_hexdigest(digest, label="Windows guest artifact"),
        require_positive_int_strict(
            manifest[f"{source}_bytes"], error_message="Invalid filesystem archive size."
        ),
        require_positive_int_strict(
            manifest["installed_bytes" if source == "rootfs" else f"{source}_workspace_bytes"],
            error_message="Invalid guest disk requirement.",
        ),
    )


def guest_platform() -> GuestPlatform:
    resource = files("plugins.manager").joinpath("windows_guest.json")
    manifest = parse_json_dict(
        resource.read_text(encoding="utf-8"), field="windows_guest", reject_duplicate_keys=True
    )
    if manifest.keys() != _FIELDS:
        raise StateError("No verified Windows guest platform is available for this build.")
    return GuestPlatform(_guest_artifact(manifest, "rootfs"), _guest_artifact(manifest, "wsl"))
