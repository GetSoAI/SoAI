"""SoAI - Durable backend installation reboot evidence [backend/core/plugins/backend_install_reboot.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from core.database.mutation_requests import MutationAdmissionDraft, MutationClaim
from core.errors.exceptions import ValidationError
from core.plugins.backend_mutation_admission import build_backend_mutation_admission
from core.plugins.backend_update_records import BackendUpdateIdentity
from core.plugins.backend_variant_ids import require_backend_variant_id
from core.serialization.json import serialize_json_compact_stable
from core.serialization.json_parsing import parse_json_dict
from core.serialization.sha256_hexdigest import is_canonical_sha256_hexdigest
from core.validation.strict_numbers import require_positive_int_strict

__all__ = ("BackendInstallReboot", "INSTALL_RECOVERY_REQUIRED")

INSTALL_RECOVERY_REQUIRED = (
    "Backend installation remains suspended. Verify prerequisites and retry or cancel the task."
)


@dataclass(frozen=True, slots=True)
class BackendInstallReboot:
    identity: BackendUpdateIdentity
    requested_variant: str
    host_boot: UUID
    owner_id: str
    claim_fence: int
    guest_variant: str | None = None
    guest_plan: str | None = None

    def __post_init__(self) -> None:
        require_positive_int_strict(self.claim_fence, error_message="Invalid installation fence.")
        if (
            not self.owner_id.strip()
            or not self.host_boot.int
            or require_backend_variant_id(self.requested_variant) != self.requested_variant
        ):
            raise ValidationError("Invalid backend installation reboot evidence.")

        if self.guest_variant is None and self.guest_plan is None:
            return
        if (
            self.guest_variant is None
            or self.guest_variant == "auto"
            or require_backend_variant_id(self.guest_variant) != self.guest_variant
            or self.requested_variant not in {"auto", self.guest_variant}
            or not is_canonical_sha256_hexdigest(str(self.guest_plan))
        ):
            raise ValidationError("Invalid resolved guest installation plan.")

    @property
    def initial_phase(self) -> str:
        return "preparing_windows_guest" if self.guest_variant is not None else "execution_started"

    @classmethod
    def from_continuation(cls, claim: MutationClaim) -> BackendInstallReboot:
        checkpoint = cls.decode(claim.target_identity, claim.execution_state)
        if claim.execution_phase == "resume_after_host_reboot":
            expected_fence = checkpoint.claim_fence + 2
        elif claim.execution_phase == "preparing_windows_guest" and checkpoint.guest_variant:
            expected_fence = checkpoint.claim_fence + 1
        else:
            raise ValidationError("Invalid installation continuation phase.")
        if claim.attempt_count != 2 or not claim.claim_owner:
            raise ValidationError("Invalid installation continuation attempt.")
        checkpoint.validate_claim(claim, expected_fence=expected_fence)
        return checkpoint

    def admission(self, task_id: str) -> MutationAdmissionDraft:
        return build_backend_mutation_admission(
            request_id=task_id,
            plugin_name=self.identity.plugin_name,
            operation_type="install_backend",
            command_fields={"backend_variant_id": self.requested_variant},
        )

    def validate_claim(
        self, claim: MutationClaim, *, expected_fence: int
    ) -> MutationAdmissionDraft:
        if (
            claim.request_id != claim.task_id
            or claim.owner_id != self.owner_id
            or claim.fencing_token != expected_fence
        ):
            raise ValidationError("Backend installation task identity changed.")
        admission = self.admission(claim.task_id)
        if claim.command_payload != admission.command_payload:
            raise ValidationError("Backend installation command changed.")
        if (
            claim.operation_type != admission.operation_type
            or claim.schema_discriminator != admission.schema_discriminator
            or claim.target_identity != admission.target_identity
            or claim.authorization_scope != admission.authorization_scope
            or claim.conflict_keys != admission.conflict_keys
        ):
            raise ValidationError("Backend installation ownership changed.")
        return admission

    def encode(self) -> str:
        return serialize_json_compact_stable(
            {
                "owner_id": self.owner_id,
                "claim_fence": self.claim_fence,
                "host_boot": str(self.host_boot),
                "package_hash": self.identity.package_hash,
                "configuration_hash": self.identity.configuration_hash,
                "backend_variant_id": self.identity.backend_variant_id,
                "requested_variant_id": self.requested_variant,
                "continuation_count": 1,
                **(
                    {"guest_variant_id": self.guest_variant, "guest_plan_sha256": self.guest_plan}
                    if self.guest_variant is not None
                    else {}
                ),
            }
        )

    @classmethod
    def decode(cls, plugin_name: str, encoded: str) -> BackendInstallReboot:
        state = parse_json_dict(encoded, field="backend_install_reboot", reject_duplicate_keys=True)
        owner = state.get("owner_id")
        if not isinstance(owner, str):
            raise ValidationError("Invalid installation owner.")
        package = state.get("package_hash")
        configuration = state.get("configuration_hash")
        variant = state.get("backend_variant_id")
        requested = state.get("requested_variant_id")
        guest_variant = state.get("guest_variant_id")
        guest_plan = state.get("guest_plan_sha256")
        if (guest_variant is not None and not isinstance(guest_variant, str)) or (
            guest_plan is not None and not isinstance(guest_plan, str)
        ):
            raise ValidationError("Invalid guest installation plan.")
        boot = state.get("host_boot")
        if configuration is not None and not isinstance(configuration, str):
            raise ValidationError("Invalid backend installation configuration digest.")
        if (
            not isinstance(package, str)
            or not isinstance(variant, str)
            or not isinstance(requested, str)
            or not isinstance(boot, str)
        ):
            raise ValidationError("Incomplete backend installation reboot evidence.")
        try:
            host_boot = UUID(boot)
        except ValueError as exception:
            raise ValidationError("Invalid host boot identity.") from exception
        checkpoint = cls(
            BackendUpdateIdentity(plugin_name, package, configuration, variant),
            requested,
            host_boot,
            owner,
            require_positive_int_strict(
                state.get("claim_fence"), error_message="Invalid installation fence."
            ),
            guest_variant,
            guest_plan,
        )
        if checkpoint.encode() != encoded:
            raise ValidationError("Invalid backend installation reboot checkpoint.")
        return checkpoint
