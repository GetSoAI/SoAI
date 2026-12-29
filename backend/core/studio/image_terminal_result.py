"""SoAI - Terminal image execution and retained ownership facts [backend/core/studio/image_terminal_result.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass

from core.errors.exceptions import StateError, ValidationError
from core.errors.payload import ErrorPublicPayload
from core.files.commit_receipt import FileCommitReceipt
from core.media.image_outcome_fields import (
    decode_image_failure,
    encode_image_failure,
    require_canonical_image_failure,
)
from core.studio.image_artifacts import ImageProducedArtifact, ImagePublicationState
from core.studio.image_execution import (
    ImageExecutionPolicy,
    ImageExecutionRecord,
    ImageExecutionSafety,
)
from core.studio.input_assets import ImageTaskAssets
from core.types.json import JSONDict, JSONValue, is_json_dict
from core.validation.record_fields import require_bool, require_int, require_json_list
from core.validation.strings import require_canonical_trimmed_json_text

__all__ = ("ImageFinalizationClaim", "ImageTerminalResult", "studio_comparison_original_indices")


def studio_comparison_original_indices(
    execution: ImageExecutionRecord,
    assets: ImageTaskAssets,
    *,
    failure: ErrorPublicPayload | None = None,
) -> frozenset[int]:
    if (
        execution.policy is not ImageExecutionPolicy.STUDIO
        or execution.snapshot.binding.operation not in ("image_edit", "image_upscale")
        or not assets.inputs
    ):
        return frozenset()
    original = assets.inputs[0]
    has_saved_archived_output = (
        execution.archived_outputs is not None and execution.archived_outputs.saved > 0
    )
    has_saved_current_output = any(
        isinstance(outcome, ImageProducedArtifact)
        and outcome.publication is ImagePublicationState.SAVED
        for outcome in execution.outcomes
    )
    retain_accepted_history = execution.snapshot.binding.operation == "image_edit" and (
        (failure is not None and failure.code != StateError.code)
        or (failure is None and execution.safety is not ImageExecutionSafety.OUTPUTS_STAGED)
    )
    if (
        original.role != "reference"
        or 0 in assets.released_originals
        or not (has_saved_archived_output or has_saved_current_output or retain_accepted_history)
    ):
        return frozenset()
    return frozenset({0})


@dataclass(frozen=True, slots=True)
class ImageFinalizationClaim:
    execution: ImageExecutionRecord
    tracking_id: str
    expected_status: str
    owner_settlement_required: bool = False
    failure: ErrorPublicPayload | None = None

    def __post_init__(self) -> None:
        if self.failure is not None:
            require_canonical_image_failure(self.failure)
        require_bool(
            self.owner_settlement_required,
            label="owner_settlement_required",
            build_error=ValidationError,
        )
        require_canonical_trimmed_json_text(
            self.tracking_id, error_message="Image finalization requires its routing owner."
        )
        require_canonical_trimmed_json_text(
            self.expected_status, error_message="Image finalization requires its active status."
        )


@dataclass(frozen=True, slots=True)
class ImageTerminalResult:
    execution: ImageExecutionRecord
    assets: ImageTaskAssets
    owner_settlement_pending: bool
    tracking_id: str
    released_output_stages: frozenset[int] = frozenset()
    cleanup_failures: tuple[ErrorPublicPayload, ...] = ()
    failure: ErrorPublicPayload | None = None

    def __post_init__(self) -> None:
        if self.failure is not None:
            require_canonical_image_failure(self.failure)
        require_canonical_trimmed_json_text(
            self.tracking_id, error_message="Terminal image settlement requires its routing owner."
        )
        require_bool(
            self.owner_settlement_pending,
            label="owner_settlement_pending",
            build_error=ValidationError,
        )
        publication_diagnostics = (
            self.execution.output_count
            if self.execution.policy is ImageExecutionPolicy.STUDIO
            and self.execution.safety is ImageExecutionSafety.OUTPUTS_STAGED
            else 0
        )
        if len(self.cleanup_failures) > publication_diagnostics + 2 or (
            self.cleanup_failures and not self.owner_settlement_pending
        ):
            raise ValidationError("Image cleanup failures require their retained resource owner.")
        for failure in self.cleanup_failures:
            require_canonical_image_failure(failure)
        receipts = self.private_output_stages
        paths = {(receipt.root_path, receipt.relative_path) for receipt in receipts}
        if len(paths) != len(receipts):
            raise ValidationError("Terminal image staging ownership must be unique.")
        for index in self.released_output_stages:
            require_int(
                index, label="released output stage", minimum=0, build_error=ValidationError
            )
            if index >= len(receipts):
                raise ValidationError("Image output stage release has no recorded ownership.")

    def require_runtime_authority(
        self, tracking_id: str, execution: ImageExecutionRecord | None
    ) -> None:
        if tracking_id != self.tracking_id or execution is None:
            raise StateError("Terminal image routing differs from its runtime authority.")
        if not execution.matches_attempt_authority(self.execution):
            raise StateError("Terminal image attempt differs from its runtime authority.")
        if (
            execution.update_sequence > self.execution.update_sequence
            or execution.clock_observed_at_ms > self.execution.clock_observed_at_ms
        ):
            raise StateError("Terminal image checkpoint predates its runtime authority.")
        if (
            execution.update_sequence == self.execution.update_sequence
            and execution.to_dict() != self.execution.to_dict()
        ):
            raise StateError("Terminal image checkpoint conflicts with its runtime authority.")

    @property
    def private_output_stages(self) -> tuple[FileCommitReceipt, ...]:
        return tuple(output.staged for output in self.execution.produced_artifacts)

    @property
    def all_outputs_saved(self) -> bool:
        archived = self.execution.archived_outputs
        if archived is not None and archived.saved + 1 != archived.total:
            return False
        return self.execution.safety is ImageExecutionSafety.OUTPUTS_STAGED and all(
            isinstance(outcome, ImageProducedArtifact)
            and outcome.publication is ImagePublicationState.SAVED
            for outcome in self.execution.outcomes
        )

    @property
    def settled(self) -> bool:
        return self.resources_settled and not any(
            output.publication is ImagePublicationState.UNCERTAIN
            for output in self.execution.produced_artifacts
        )

    @property
    def retained_original_indices(self) -> frozenset[int]:
        return studio_comparison_original_indices(self.execution, self.assets, failure=self.failure)

    @property
    def resources_settled(self) -> bool:
        if self.owner_settlement_pending:
            return False
        originals = frozenset(range(len(self.assets.inputs))) - self.retained_original_indices
        execution_copies = frozenset(
            index
            for index, snapshot in enumerate(self.assets.inputs)
            if snapshot.execution_copy is not None
        )
        return (
            self.assets.released_originals == originals
            and self.assets.released_execution_copies == execution_copies
            and self.released_output_stages == frozenset(range(len(self.private_output_stages)))
        )

    def to_dict(self) -> JSONDict:
        return {
            "image_execution": self.execution.to_dict(),
            "task_assets": self.assets.to_dict(),
            "owner_settlement_pending": self.owner_settlement_pending,
            "tracking_id": self.tracking_id,
            "released_output_stages": sorted(self.released_output_stages),
            "cleanup_failures": [
                encode_image_failure(failure) for failure in self.cleanup_failures
            ],
            "failure": encode_image_failure(self.failure) if self.failure is not None else None,
        }

    @classmethod
    def from_dict(cls, value: JSONValue) -> ImageTerminalResult:
        if not is_json_dict(value) or set(value) != {
            "image_execution",
            "task_assets",
            "owner_settlement_pending",
            "tracking_id",
            "released_output_stages",
            "cleanup_failures",
            "failure",
        }:
            raise ValidationError("Terminal image result fields are invalid.")
        released_values = require_json_list(
            value["released_output_stages"],
            label="released_output_stages",
            build_error=ValidationError,
        )
        released_indices = tuple(
            require_int(
                entry, label="released output stage", minimum=0, build_error=ValidationError
            )
            for entry in released_values
        )
        if len(set(released_indices)) != len(released_indices):
            raise ValidationError("Image output stage release facts must be unique.")
        return cls(
            execution=ImageExecutionRecord.from_dict(value["image_execution"]),
            assets=ImageTaskAssets.from_dict(value["task_assets"]),
            owner_settlement_pending=require_bool(
                value["owner_settlement_pending"],
                label="owner_settlement_pending",
                build_error=ValidationError,
            ),
            tracking_id=require_canonical_trimmed_json_text(
                value["tracking_id"],
                error_message="Terminal image settlement requires its routing owner.",
            ),
            released_output_stages=frozenset(released_indices),
            cleanup_failures=tuple(
                decode_image_failure(failure)
                for failure in require_json_list(
                    value["cleanup_failures"], label="cleanup_failures", build_error=ValidationError
                )
            ),
            failure=(
                decode_image_failure(value["failure"]) if value["failure"] is not None else None
            ),
        )
