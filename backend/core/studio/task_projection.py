"""SoAI - Authorized Studio recipe and output projections [backend/core/studio/task_projection.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from functools import partial
from typing import TYPE_CHECKING

from core.errors.exceptions import SoAIError, ValidationError
from core.media.image_contracts import (
    ImageEditIntent,
    ImageGenerationIntent,
    image_canonical_parameter_roles,
)
from core.media.image_descriptor_encoding import encode_image_operation_descriptor
from core.media.image_outcome_fields import encode_image_failure, is_safe_image_detail_identifier
from core.media.image_runtime_result import ImageBlockedOutput, ImageFailedOutput
from core.models.image_operation_profiles import resolve_image_parameter_values
from core.models.image_request_parameters import validate_image_operation_parameters
from core.models.parameter_schema_contract import resolve_semantic_parameter_name
from core.studio.image_artifacts import ImageProducedArtifact
from core.studio.image_execution import ImageExecutionRecord, ImageExecutionSafety
from core.studio.image_publication import (
    global_image_artifact,
    image_receipt_workspace_path,
    studio_output_receipt,
)
from core.studio.image_recipe import ImageRecipeRecord
from core.studio.operation_policy import (
    IMAGE_NATIVE_CLEANUP_MESSAGE,
    IMAGE_NATIVE_CLEANUP_PHASE,
    IMAGE_TIMEOUT_CLEANUP_MESSAGE,
    IMAGE_TIMEOUT_CLEANUP_PHASE,
)
from core.types.json import JSONDict, JSONValue, is_json_dict

if TYPE_CHECKING:
    from collections.abc import Callable

    from core.files.commit_receipt import FileCommitReceipt
    from core.studio.capture_candidate import ImageCaptureCandidate
    from core.studio.image_artifacts import ImageArtifactOutcome
    from core.studio.image_execution_snapshot import ImageExecutionSnapshot
    from core.studio.image_terminal_result import ImageTerminalResult

__all__ = (
    "project_image_outcomes",
    "project_recorded_image_outcome",
    "project_studio_output_progress",
    "project_image_terminal_cleanup",
    "project_studio_image",
    "project_studio_image_member",
    "project_studio_image_reason",
    "resolve_active_image_cleanup_message",
)


def resolve_active_image_cleanup_message(progress_details: str | None) -> str | None:
    if progress_details == IMAGE_TIMEOUT_CLEANUP_PHASE:
        return IMAGE_TIMEOUT_CLEANUP_MESSAGE
    if progress_details == IMAGE_NATIVE_CLEANUP_PHASE:
        return IMAGE_NATIVE_CLEANUP_MESSAGE
    return None


def project_image_terminal_cleanup(terminal: ImageTerminalResult) -> JSONDict:
    result: JSONDict = {"cleanup_pending": not terminal.settled}
    if terminal.cleanup_failures:
        result["cleanup_failures"] = [
            encode_image_failure(failure) for failure in terminal.cleanup_failures
        ]
    return result


def project_studio_image(
    task_id: str,
    recipe: ImageRecipeRecord,
    execution: ImageExecutionRecord,
    *,
    detail: bool,
    read_files: bool,
    terminal: bool,
) -> JSONDict:
    outcomes = project_image_outcomes(
        execution,
        terminal=terminal,
        include_metadata=True,
        resolve_receipt=(
            partial(studio_output_receipt, task_id, recipe.publication_workspace)
            if detail and read_files
            else None
        ),
    )
    result: JSONDict = {
        "operation": recipe.requested.operation,
        "model": recipe.requested.model,
        "output_count": execution.output_count,
        "outputs": outcomes,
    }
    if isinstance(recipe.requested, ImageGenerationIntent | ImageEditIntent):
        result["prompt"] = recipe.requested.prompt
    if (progress := project_studio_output_progress(execution)) is not None:
        result["output_progress"] = progress
    if detail:
        requested = recipe.encode_requested()
        if not read_files:
            for field in ("references", "mask", "source"):
                requested.pop(field, None)
        if recipe.requested_delivery_encoding is None:
            result["effective_delivery_format"] = (
                "jpeg" if recipe.default_delivery_format else "default"
            )
        result["requested"] = requested
        result["executed_model"] = execution.snapshot.universal_id
        candidate = recipe.selected_candidate(execution.snapshot)
        result["resolved_parameters"] = (
            dict(candidate.resolved_parameters)
            if candidate.resolved_parameters is not None
            else None
        )
        result["execution"] = {
            "source_model_id": execution.snapshot.source_model_id,
            "artifact_revision": execution.snapshot.artifact_revision,
            "installed_variant": execution.snapshot.installed_variant,
            "pipeline_implementation": execution.snapshot.pipeline_implementation,
            "parameter_profile_id": execution.snapshot.binding.parameter_profile_id,
        }
        provenance = dict(recipe.provenance) if recipe.provenance is not None else None
        if provenance is not None:
            provenance.pop("origin", None)
        if provenance is not None and not read_files:
            provenance.pop("source_output", None)
            references = provenance.get("references")
            if is_json_dict(references):
                references.pop("source_output", None)
        result["provenance"] = provenance
    return result


def project_studio_output_progress(execution: ImageExecutionRecord) -> JSONDict | None:
    progress = execution.archived_outputs
    if progress is None:
        return None
    if execution.outcomes:
        progress = progress.include(execution.outcomes[0])
    return {**progress.to_dict(), "settled": progress.settled}


def project_image_outcomes(
    execution: ImageExecutionRecord,
    *,
    terminal: bool,
    include_metadata: bool = False,
    resolve_receipt: Callable[[ImageProducedArtifact], FileCommitReceipt | None] | None = None,
) -> list[JSONValue]:
    recorded = {
        outcome.index: outcome
        for outcome in (*execution.outcomes, *execution.pending_output_stages)
    }
    outcomes: list[JSONValue] = []
    for index in range(execution.output_count):
        output = recorded.get(index)
        global_index = execution.global_output_index(index)
        if output is None:
            outcomes.append(
                {
                    "index": global_index,
                    "type": "unproduced",
                    "attempt": (
                        "not_started"
                        if execution.safety
                        in {ImageExecutionSafety.UNATTEMPTED, ImageExecutionSafety.NOT_EXECUTED}
                        else "unconfirmed"
                    ),
                }
                if terminal
                else {"index": global_index, "publication": "unsaved", "availability": "unverified"}
            )
            continue
        outcomes.append(
            project_recorded_image_outcome(
                output,
                global_index,
                execution.snapshot if execution.archived_outputs is not None else None,
                include_metadata=include_metadata,
                receipt=(
                    resolve_receipt(global_image_artifact(execution, output))
                    if resolve_receipt is not None and isinstance(output, ImageProducedArtifact)
                    else None
                ),
            )
        )
    return outcomes


def project_recorded_image_outcome(
    output: ImageArtifactOutcome,
    index: int,
    snapshot: ImageExecutionSnapshot | None,
    *,
    include_metadata: bool = True,
    receipt: FileCommitReceipt | None = None,
) -> JSONDict:
    result: JSONDict = {
        "index": index,
        "type": "produced" if isinstance(output, ImageProducedArtifact) else output.type,
    }
    if include_metadata and snapshot is not None:
        result["executed_model"] = snapshot.universal_id
    if isinstance(output, ImageProducedArtifact):
        result.update(publication=output.publication.value, availability=output.availability.value)
        if include_metadata:
            result.update(
                verified_at_ms=output.verified_at_ms,
                content_type=output.content_type,
                width=output.geometry.width,
                height=output.geometry.height,
                size_bytes=output.staged.file_identity.size,
                actual_seed=output.actual_seed,
            )
        if receipt is not None:
            result.update(
                workspace_path=image_receipt_workspace_path(receipt),
                sha256=receipt.sha256_hex,
            )
    elif include_metadata and isinstance(output, ImageFailedOutput):
        result["error"] = encode_image_failure(output.error)
    elif include_metadata and isinstance(output, ImageBlockedOutput):
        result["reason"] = output.reason
    return result


def project_studio_image_reason(failure: SoAIError, *, default: str) -> str:
    reason = (failure.public_details or {}).get("reason")
    return (
        reason if isinstance(reason, str) and is_safe_image_detail_identifier(reason) else default
    )


def project_studio_image_member(
    candidate: ImageCaptureCandidate, saved: JSONDict, overrides: JSONDict
) -> JSONDict:
    definitions = dict(candidate.profile.definitions)
    picker_definitions = {
        name: definitions[name]
        for role in sorted(image_canonical_parameter_roles())
        if (name := resolve_semantic_parameter_name(definitions, role)) is not None
    }
    options: JSONDict = {
        "model": candidate.universal_id,
        "constraints": encode_image_operation_descriptor(candidate.operation),
        "parameter_definitions": picker_definitions,
    }
    try:
        values = resolve_image_parameter_values(
            definitions, saved_values=saved, member_values=overrides, request_values={}
        )
        if candidate.operation.upscale is None:
            validate_image_operation_parameters(
                candidate.operation,
                definitions,
                values,
                masked=candidate.operation.mask.mode != "forbidden",
            )
    except ValidationError as failure:
        options["default_error"] = project_studio_image_reason(
            failure, default="image_parameter_invalid"
        )
    else:
        options["defaults"] = {name: values[name] for name in picker_definitions if name in values}
    return options
