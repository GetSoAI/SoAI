"""SoAI - Validated model discovery report boundary [backend/core/models/discovery_report.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass, field

from core.errors.exceptions import ValidationError
from core.models.discovery_snapshot import ModelDiscoverySnapshot
from core.types.json import JSONDict
from core.validation.strict_numbers import require_positive_int_strict

__all__ = ("ModelDiscoveryReport",)


@dataclass(frozen=True, slots=True)
class ModelDiscoveryReport:
    type: str
    sequence: int
    artifact_path: str
    name: str | None
    snapshot: ModelDiscoverySnapshot | None
    reason: str | None
    bytes_processed: int | None
    total_bytes: int | None
    rejected_provider_configuration_fingerprints: dict[str, str] = field(
        default_factory=dict[str, str]
    )
    rejection_is_stable: bool = False
    verification_attempt: int | None = None

    @property
    def provider_configuration_fingerprints(self) -> dict[str, str]:
        if self.snapshot is not None:
            return self.snapshot.provider_configuration_fingerprints
        return self.rejected_provider_configuration_fingerprints

    @classmethod
    def from_dict(cls, value: JSONDict) -> ModelDiscoveryReport:
        report_type = value.get("type")
        path = value.get("artifact_path")
        if not isinstance(report_type, str) or report_type not in {
            "candidate",
            "progress",
            "ready",
            "rejected",
        }:
            raise ValidationError("Plugin discovery report type is invalid.")
        if not isinstance(path, str) or not path or "\x00" in path:
            raise ValidationError("Plugin discovery artifact identity is invalid.")
        name, reason = value.get("name"), value.get("reason")
        if (name is not None and not isinstance(name, str)) or (
            reason is not None and not isinstance(reason, str)
        ):
            raise ValidationError("Plugin discovery report labels are invalid.")
        processed, total = value.get("bytes_processed"), value.get("total_bytes")
        for amount in (processed, total):
            if amount is not None and (
                not isinstance(amount, int)
                or isinstance(amount, bool)
                or amount < 0
                or amount > 2**63 - 1
            ):
                raise ValidationError("Plugin discovery byte progress is invalid.")
        if isinstance(processed, int) and isinstance(total, int) and processed > total:
            raise ValidationError("Plugin discovery byte progress exceeds its total.")
        attempt = value.get("verification_attempt")
        if attempt is not None and (
            report_type != "progress" or processed is None or total is None
        ):
            raise ValidationError("A verification attempt requires a byte progress report.")
        stable = value.get("rejection_is_stable", False)
        if not isinstance(stable, bool) or (
            stable and (report_type != "rejected" or reason != "invalid_artifact")
        ):
            raise ValidationError("Stable discovery rejection requires an invalid artifact report.")
        fingerprints = value.get("provider_configuration_fingerprints", {})
        observation = (
            ModelDiscoverySnapshot.from_dict(
                {
                    "models": value.get("models", {}) if report_type == "ready" else {},
                    "provider_configuration_fingerprints": fingerprints,
                    "inventory_complete": False,
                }
            )
            if report_type in {"ready", "rejected"}
            else None
        )
        return cls(
            report_type,
            require_positive_int_strict(
                value.get("sequence"), error_message="Discovery report sequence is invalid."
            ),
            path,
            name,
            observation if report_type == "ready" else None,
            reason,
            processed if isinstance(processed, int) else None,
            total if isinstance(total, int) else None,
            (
                observation.provider_configuration_fingerprints
                if observation is not None and report_type == "rejected"
                else {}
            ),
            stable,
            (
                require_positive_int_strict(
                    attempt, error_message="Discovery verification attempt is invalid."
                )
                if attempt is not None
                else None
            ),
        )
