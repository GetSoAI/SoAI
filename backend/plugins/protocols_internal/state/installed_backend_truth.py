"""SoAI - Verified installed backend truth fenced by installation epochs [backend/plugins/protocols_internal/state/installed_backend_truth.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass, field

from core.plugins.backend_variant_status import (
    read_installed_backend_variant_id,
    status_reports_installed_backend,
)
from core.types.json import JSONDict
from core.validation.strings import coerce_optional_trimmed_str

__all__ = (
    "INSTALLED_VARIANT_RESOLUTION_RESOLVED",
    "InstalledBackendTruth",
    "VerifiedInstalledBackend",
)

INSTALLED_VARIANT_RESOLUTION_RESOLVED = "resolved"


@dataclass(frozen=True, slots=True)
class VerifiedInstalledBackend:
    package_hash: str
    epoch: int
    backend_installed: bool
    installed_variant_id: str | None
    installed_backend_version: str | None

    @classmethod
    def from_status(
        cls, status_payload: JSONDict, *, package_hash: str, epoch: int
    ) -> VerifiedInstalledBackend:
        backend_installed = status_reports_installed_backend(status_payload)
        return cls(
            package_hash=package_hash,
            epoch=epoch,
            backend_installed=backend_installed,
            installed_variant_id=read_installed_backend_variant_id(status_payload),
            installed_backend_version=(
                coerce_optional_trimmed_str(status_payload.get("backend_version"))
                if backend_installed
                else None
            ),
        )

    def to_resolution(self) -> JSONDict:
        return {
            "backend_installed": self.backend_installed,
            "installed_variant_id": self.installed_variant_id,
            "installed_backend_version": self.installed_backend_version,
            "installed_variant_resolution": INSTALLED_VARIANT_RESOLUTION_RESOLVED,
        }


@dataclass(slots=True)
class InstalledBackendTruth:
    verified: dict[str, VerifiedInstalledBackend] = field(
        default_factory=dict[str, VerifiedInstalledBackend]
    )
    epochs: dict[str, int] = field(default_factory=dict[str, int])
    checked_without_host_files: dict[str, tuple[str, int]] = field(
        default_factory=dict[str, tuple[str, int]]
    )

    def capture_epoch(self, plugin_name: str) -> int:
        return self.epochs.get(plugin_name, 0)

    def invalidate(self, plugin_name: str) -> None:
        self.epochs[plugin_name] = self.capture_epoch(plugin_name) + 1
        self.verified.pop(plugin_name, None)

    def read(self, plugin_name: str, package_hash: str | None) -> VerifiedInstalledBackend | None:
        verified = self.verified.get(plugin_name)
        if (
            verified is None
            or package_hash is None
            or verified.package_hash != package_hash
            or verified.epoch != self.capture_epoch(plugin_name)
        ):
            return None
        return verified

    def publish(self, plugin_name: str, verified: VerifiedInstalledBackend) -> bool:
        if verified.epoch != self.capture_epoch(plugin_name):
            return False
        self.verified[plugin_name] = verified
        return True

    def record_check_without_host_files(
        self, plugin_name: str, package_hash: str, epoch: int
    ) -> None:
        self.checked_without_host_files[plugin_name] = (package_hash, epoch)

    def was_checked_without_host_files(self, plugin_name: str, package_hash: str | None) -> bool:
        return package_hash is not None and self.checked_without_host_files.get(plugin_name) == (
            package_hash,
            self.capture_epoch(plugin_name),
        )
