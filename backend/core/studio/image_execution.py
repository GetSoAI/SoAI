"""SoAI - Internal durable image execution records [backend/core/studio/image_execution.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass, replace
from enum import StrEnum
from typing import TYPE_CHECKING

from core.errors.exceptions import ValidationError
from core.openai.image_model_validation import validate_image_count
from core.studio.image_artifacts import (
    ImageProducedArtifact,
    ImagePublicationState,
    decode_image_artifact_outcome,
    encode_image_artifact_outcome,
    image_outcomes_match_allowing_availability,
    validate_image_artifact_identities,
)
from core.studio.image_execution_snapshot import ImageExecutionSnapshot
from core.studio.operation_deadline import DEFAULT_IMAGE_EXECUTION_DURATION_MS
from core.studio.output_progress import StudioOutputProgress, is_settled_studio_output
from core.types.json import JSONDict, JSONValue, is_json_dict
from core.validation.epoch import require_unix_epoch_ms
from core.validation.record_fields import require_int, require_json_list
from core.validation.strict_numbers import (
    require_non_negative_int_strict,
    require_positive_int_strict,
)
from core.validation.strings import require_canonical_trimmed_json_text

if TYPE_CHECKING:
    from core.studio.image_artifacts import ImageArtifactOutcome

__all__ = (
    "IMAGE_RECORD_CONTRACT_VERSION",
    "ImageExecutionPolicy",
    "ImageExecutionSafety",
    "ImageExecutionRecord",
)

IMAGE_RECORD_CONTRACT_VERSION = 1


class ImageExecutionPolicy(StrEnum):
    STUDIO = "studio"
    LOCAL_OPENAI = "local_openai"


class ImageExecutionSafety(StrEnum):
    UNATTEMPTED = "unattempted"
    MAY_HAVE_EXECUTED = "may_have_executed"
    NOT_EXECUTED = "not_executed"
    OUTPUTS_STAGED = "outputs_staged"


@dataclass(frozen=True, slots=True)
class ImageExecutionRecord:
    policy: ImageExecutionPolicy
    snapshot: ImageExecutionSnapshot
    output_count: int
    maximum_attempts: int
    clock_observed_at_ms: int
    safety: ImageExecutionSafety
    attempt_token: str | None
    outcomes: tuple[ImageArtifactOutcome, ...] = ()
    update_sequence: int = 0
    pending_output_stages: tuple[ImageProducedArtifact, ...] = ()
    authorized_attempts: int = 0
    execution_started_at_ms: int | None = None
    execution_duration_ms: int = DEFAULT_IMAGE_EXECUTION_DURATION_MS
    archived_outputs: StudioOutputProgress | None = None

    def __post_init__(self) -> None:
        require_unix_epoch_ms(
            self.clock_observed_at_ms, error_message="Image clock checkpoint is invalid."
        )
        require_int(
            self.execution_duration_ms,
            label="execution_duration_ms",
            minimum=1,
            build_error=ValidationError,
        )
        if self.execution_started_at_ms is not None:
            require_unix_epoch_ms(
                self.execution_started_at_ms, error_message="Image execution start is invalid."
            )
            require_unix_epoch_ms(
                self.execution_started_at_ms + self.execution_duration_ms,
                error_message="Image execution expiry is invalid.",
            )
        require_int(self.output_count, label="output_count", minimum=1, build_error=ValidationError)
        validate_image_count(self.output_count)
        if self.archived_outputs is not None and (
            self.policy is not ImageExecutionPolicy.STUDIO
            or self.output_count != 1
            or self.archived_outputs.settled >= self.archived_outputs.total
        ):
            raise ValidationError("Counted image execution requires one current Studio output.")
        require_int(
            self.maximum_attempts, label="maximum_attempts", minimum=1, build_error=ValidationError
        )
        require_int(
            self.authorized_attempts,
            label="authorized_attempts",
            minimum=0,
            build_error=ValidationError,
        )
        if self.authorized_attempts > self.maximum_attempts:
            raise ValidationError("Image execution exceeded its accepted attempt limit.")
        require_int(
            self.update_sequence, label="update_sequence", minimum=0, build_error=ValidationError
        )
        if (
            self.execution_started_at_ms is not None
            and self.execution_started_at_ms > self.clock_observed_at_ms
        ):
            raise ValidationError("Image execution start exceeds its clock checkpoint.")
        if (
            self.execution_started_at_ms is None
            and self.safety is not ImageExecutionSafety.UNATTEMPTED
        ):
            raise ValidationError("An image attempt requires its original execution start.")
        if self.safety is ImageExecutionSafety.UNATTEMPTED:
            if self.attempt_token is not None:
                raise ValidationError("Unattempted image execution cannot own an attempt token.")
        else:
            if self.snapshot.lifecycle_epoch is None:
                raise ValidationError("An image attempt requires an affirmative lifecycle epoch.")
            require_canonical_trimmed_json_text(
                self.attempt_token, error_message="Image attempt token is invalid."
            )
        if self.safety is not ImageExecutionSafety.UNATTEMPTED and self.authorized_attempts == 0:
            raise ValidationError("Image attempt count differs from its execution authority.")
        if self.safety is ImageExecutionSafety.OUTPUTS_STAGED:
            if len(self.outcomes) != self.output_count or any(
                outcome.index != index for index, outcome in enumerate(self.outcomes)
            ):
                raise ValidationError(
                    "Staged image outcomes must account for every accepted output."
                )
        elif self.outcomes:
            raise ValidationError("Image outcomes require durable staging before publication.")
        if self.pending_output_stages and self.safety is not ImageExecutionSafety.MAY_HAVE_EXECUTED:
            raise ValidationError("Incomplete image staging requires its ambiguous attempt owner.")
        if len(self.pending_output_stages) > self.output_count:
            raise ValidationError("Image staging exceeds the accepted output count.")
        pending_indices = tuple(output.index for output in self.pending_output_stages)
        if pending_indices != tuple(sorted(set(pending_indices))) or any(
            index >= self.output_count for index in pending_indices
        ):
            raise ValidationError("Pending image stages require unique ordered accepted indices.")
        if any(
            output.publication is not ImagePublicationState.UNSAVED
            for output in self.pending_output_stages
        ):
            raise ValidationError("Pending image stages cannot invent publication facts.")
        validate_image_artifact_identities(self.produced_artifacts)

    @property
    def produced_artifacts(self) -> tuple[ImageProducedArtifact, ...]:
        return tuple(
            outcome
            for outcome in (*self.outcomes, *self.pending_output_stages)
            if isinstance(outcome, ImageProducedArtifact)
        )

    def global_output_index(self, invocation_index: int) -> int:
        return invocation_index + (self.archived_outputs.settled if self.archived_outputs else 0)

    @property
    def has_settled_studio_output(self) -> bool:
        return self.archived_outputs is not None and any(
            map(is_settled_studio_output, self.outcomes)
        )

    @property
    def can_authorize_attempt(self) -> bool:
        return (
            self.safety in {ImageExecutionSafety.UNATTEMPTED, ImageExecutionSafety.NOT_EXECUTED}
            and self.authorized_attempts < self.maximum_attempts
        )

    @property
    def can_replay(self) -> bool:
        return self.can_authorize_attempt or self.safety is ImageExecutionSafety.OUTPUTS_STAGED

    @property
    def has_workspace_publication_to_reconcile(self) -> bool:
        return (
            self.policy is ImageExecutionPolicy.STUDIO
            and self.safety is ImageExecutionSafety.OUTPUTS_STAGED
            and any(
                output.publication is ImagePublicationState.UNCERTAIN
                for output in self.produced_artifacts
            )
        )

    def matches_attempt_authority(self, other: ImageExecutionRecord) -> bool:
        return (
            self.execution_started_at_ms == other.execution_started_at_ms
            and self.execution_duration_ms == other.execution_duration_ms
            and self.policy == other.policy
            and self.snapshot.to_dict() == other.snapshot.to_dict()
            and self.attempt_token == other.attempt_token
            and self.output_count == other.output_count
            and self.maximum_attempts == other.maximum_attempts
            and self.authorized_attempts == other.authorized_attempts
            and self.archived_outputs == other.archived_outputs
        )

    def matches_checkpoint_allowing_availability(self, current: ImageExecutionRecord) -> bool:
        if self == current:
            return True
        if (
            current.update_sequence <= self.update_sequence
            or current.clock_observed_at_ms < self.clock_observed_at_ms
            or not image_outcomes_match_allowing_availability(self.outcomes, current.outcomes)
        ):
            return False
        return (
            replace(
                self,
                update_sequence=current.update_sequence,
                clock_observed_at_ms=current.clock_observed_at_ms,
                outcomes=current.outcomes,
            )
            == current
        )

    def to_dict(self) -> JSONDict:
        result: JSONDict = {
            "execution_started_at_ms": self.execution_started_at_ms,
            "execution_duration_ms": self.execution_duration_ms,
            "contract_version": IMAGE_RECORD_CONTRACT_VERSION,
            "policy": self.policy.value,
            "snapshot": self.snapshot.to_dict(),
            "output_count": self.output_count,
            "maximum_attempts": self.maximum_attempts,
            "clock_observed_at_ms": self.clock_observed_at_ms,
            "authorized_attempts": self.authorized_attempts,
            "safety": self.safety.value,
            "attempt_token": self.attempt_token,
            "outcomes": [encode_image_artifact_outcome(outcome) for outcome in self.outcomes],
            "update_sequence": self.update_sequence,
            "pending_output_stages": [output.to_dict() for output in self.pending_output_stages],
        }
        if self.archived_outputs is not None:
            result["archived_outputs"] = self.archived_outputs.to_dict()
        return result

    @classmethod
    def from_dict(cls, value: JSONValue) -> ImageExecutionRecord:
        if not is_json_dict(value) or set(value) - {"archived_outputs"} != {
            "execution_started_at_ms",
            "execution_duration_ms",
            "contract_version",
            "policy",
            "snapshot",
            "output_count",
            "maximum_attempts",
            "clock_observed_at_ms",
            "authorized_attempts",
            "safety",
            "attempt_token",
            "outcomes",
            "update_sequence",
            "pending_output_stages",
        }:
            raise ValidationError("Image execution record fields are invalid.")
        version = require_int(
            value["contract_version"],
            label="contract_version",
            minimum=1,
            build_error=ValidationError,
        )
        if version != IMAGE_RECORD_CONTRACT_VERSION:
            raise ValidationError("Image execution record contract version is unsupported.")
        policy = value["policy"]
        safety = value["safety"]
        if not isinstance(policy, str) or not isinstance(safety, str):
            raise ValidationError("Image execution policy or safety state is invalid.")
        try:
            execution_policy = ImageExecutionPolicy(policy)
            execution_safety = ImageExecutionSafety(safety)
        except ValueError as exception:
            raise ValidationError(
                "Image execution policy or safety state is invalid."
            ) from exception
        token = value["attempt_token"]
        if token is not None and not isinstance(token, str):
            raise ValidationError("Image attempt token is invalid.")
        output_count = require_int(
            value["output_count"], label="output_count", minimum=1, build_error=ValidationError
        )
        outcomes = require_json_list(
            value["outcomes"], label="outcomes", build_error=ValidationError
        )
        pending = require_json_list(
            value["pending_output_stages"],
            label="pending_output_stages",
            build_error=ValidationError,
        )
        if len(outcomes) > output_count or len(pending) > output_count:
            raise ValidationError("Image output records exceed the accepted output count.")
        return cls(
            execution_started_at_ms=(
                None
                if value["execution_started_at_ms"] is None
                else require_unix_epoch_ms(
                    value["execution_started_at_ms"],
                    error_message="Image execution start is invalid.",
                )
            ),
            execution_duration_ms=require_positive_int_strict(
                value["execution_duration_ms"], error_message="Image execution duration is invalid."
            ),
            policy=execution_policy,
            snapshot=ImageExecutionSnapshot.from_dict(value["snapshot"]),
            output_count=output_count,
            maximum_attempts=require_positive_int_strict(
                value["maximum_attempts"], error_message="Image attempt limit is invalid."
            ),
            clock_observed_at_ms=require_unix_epoch_ms(
                value["clock_observed_at_ms"], error_message="Image clock checkpoint is invalid."
            ),
            authorized_attempts=require_non_negative_int_strict(
                value["authorized_attempts"], error_message="Image attempt count is invalid."
            ),
            safety=execution_safety,
            attempt_token=token,
            outcomes=tuple(decode_image_artifact_outcome(outcome) for outcome in outcomes),
            update_sequence=require_non_negative_int_strict(
                value["update_sequence"], error_message="Image checkpoint sequence is invalid."
            ),
            pending_output_stages=tuple(
                ImageProducedArtifact.from_dict(entry) for entry in pending
            ),
            archived_outputs=(
                StudioOutputProgress.from_dict(value["archived_outputs"])
                if "archived_outputs" in value
                else None
            ),
        )
