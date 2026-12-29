"""SoAI - Image-owned task metadata preservation [backend/core/studio/task_metadata.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Mapping

from core.errors.exceptions import ValidationError
from core.media.image_request_delivery import IMAGE_DELIVERY_FIELD, encode_image_delivery_field
from core.studio.history_search import STUDIO_IMAGE_SCOPE
from core.studio.image_execution import ImageExecutionPolicy, ImageExecutionRecord
from core.studio.image_operations import IMAGE_OPERATION_TASK_TYPES
from core.studio.image_recipe import ImageRecipeRecord
from core.studio.submission import StudioSubmissionRecord
from core.tasks.type_catalog import (
    TASK_TYPE_IMAGE_EDIT,
    TASK_TYPE_IMAGE_GENERATION,
    TASK_TYPE_IMAGE_VARIATION,
    TASK_TYPE_STUDIO_JOB,
    TaskTypeId,
)
from core.types.dict import FrozenJsonDict, freeze_json_dict
from core.types.json import JSONValue, is_json_dict

__all__ = (
    "has_image_task_metadata",
    "preserve_image_task_metadata",
    "resolve_image_task_metadata",
    "validate_image_execution_policy",
    "resolve_image_task_recipe",
    "resolve_image_task_type",
    "studio_image_scope_matches",
    "project_public_task_type",
)

IMAGE_TASK_METADATA_SECTIONS = (
    "studio_submission",
    "studio_history",
    "image_recipe",
    "operation_deadline",
    "task_assets",
)


def studio_image_scope_matches(
    metadata: Mapping[str, JSONValue], *, allow_missing: bool = False
) -> bool:
    if not is_json_dict(metadata.get("studio_submission")):
        return False
    history = metadata.get("studio_history")
    if not is_json_dict(history):
        return allow_missing and "studio_history" not in metadata
    return history.get("scope") == STUDIO_IMAGE_SCOPE or (allow_missing and "scope" not in history)


def resolve_image_task_type(
    task_type: TaskTypeId, metadata: Mapping[str, JSONValue]
) -> TaskTypeId | None:
    if task_type in (TASK_TYPE_IMAGE_GENERATION, TASK_TYPE_IMAGE_EDIT, TASK_TYPE_IMAGE_VARIATION):
        return task_type
    if task_type != TASK_TYPE_STUDIO_JOB or not studio_image_scope_matches(metadata):
        return None
    recipe = metadata.get("image_recipe")
    requested = recipe.get("requested") if is_json_dict(recipe) else None
    operation = requested.get("operation") if is_json_dict(requested) else None
    return next(
        (
            public_type
            for image_operation, public_type in IMAGE_OPERATION_TASK_TYPES
            if image_operation == operation
        ),
        None,
    )


def project_public_task_type(
    task_type: TaskTypeId, metadata: Mapping[str, JSONValue]
) -> TaskTypeId:
    return resolve_image_task_type(task_type, metadata) or task_type


def has_image_task_metadata(metadata: Mapping[str, JSONValue]) -> bool:
    history = metadata.get("studio_history")
    return (
        "image_recipe" in metadata
        or "image_record_rejected" in metadata
        or (
            "studio_submission" in metadata
            and (not is_json_dict(history) or history.get("scope") == STUDIO_IMAGE_SCOPE)
        )
    )


def validate_image_execution_policy(
    metadata: Mapping[str, JSONValue], execution: ImageExecutionRecord
) -> None:
    studio_namespace = "studio_submission" in metadata
    if studio_namespace != (execution.policy is ImageExecutionPolicy.STUDIO):
        raise ValidationError(
            "Image execution policy differs from its accepted submission namespace."
        )
    if studio_namespace:
        if not studio_image_scope_matches(metadata, allow_missing=True):
            raise ValidationError(
                "Image execution conflicts with its persisted Studio media scope."
            )
        StudioSubmissionRecord.from_dict(metadata["studio_submission"])


def resolve_image_task_recipe(
    metadata: Mapping[str, JSONValue],
    execution: ImageExecutionRecord,
    request_payload: Mapping[str, JSONValue] | None = None,
) -> ImageRecipeRecord:
    validate_image_execution_policy(metadata, execution)
    recipe = ImageRecipeRecord.from_dict(metadata.get("image_recipe"))
    progress = execution.archived_outputs
    if recipe.total_count != (progress.total if progress is not None else None):
        raise ValidationError("Image execution total differs from its accepted recipe.")
    recipe.selected_candidate(execution.snapshot)
    if recipe.requested.operation != execution.snapshot.binding.operation:
        raise ValidationError("Image recipe operation differs from its accepted execution.")
    if request_payload is not None and dict(recipe.effective_request) != dict(request_payload):
        raise ValidationError("Image request differs from its immutable accepted recipe.")
    if execution.policy is ImageExecutionPolicy.STUDIO:
        if recipe.effective_request.get("_image_parameter_overrides", {}) != dict(
            recipe.requested.overrides
        ):
            raise ValidationError("Studio parameter overrides differ from the requested recipe.")
        if recipe.effective_request.get(IMAGE_DELIVERY_FIELD) != encode_image_delivery_field(
            recipe.requested
        ).get(IMAGE_DELIVERY_FIELD):
            raise ValidationError("Studio delivery size differs from the requested recipe.")
        submission = StudioSubmissionRecord.from_dict(metadata.get("studio_submission"))
        if recipe.default_delivery_format is not None and submission.namespace != "studio":
            raise ValidationError("Only interactive Studio work can capture a delivery default.")
        if recipe.original_delivery is not None and submission.namespace != "studio_tool":
            raise ValidationError("Original edit delivery requires Studio tool ownership.")
        if submission.fingerprint != recipe.submission_fingerprint:
            raise ValidationError("Image submission fingerprint differs from its immutable recipe.")
        if recipe.publication_workspace is None:
            raise ValidationError("Studio image work requires its accepted workspace authority.")
    elif recipe.publication_workspace is not None:
        raise ValidationError(
            "Public image work cannot acquire Studio workspace publication authority."
        )
    return recipe


def preserve_image_task_metadata(owner: FrozenJsonDict, incoming: FrozenJsonDict) -> FrozenJsonDict:
    payload = dict(incoming)
    for section in IMAGE_TASK_METADATA_SECTIONS:
        if section in owner:
            payload[section] = owner[section]
        else:
            payload.pop(section, None)
    return freeze_json_dict(payload)


def resolve_image_task_metadata(
    current: FrozenJsonDict,
    incoming: FrozenJsonDict,
    current_execution: ImageExecutionRecord | None,
    selected_execution: ImageExecutionRecord | None,
) -> FrozenJsonDict:
    immutable_owner = (
        current if has_image_task_metadata(current) or current_execution is not None else incoming
    )
    payload = dict(preserve_image_task_metadata(immutable_owner, incoming))
    asset_owner = (
        current
        if current_execution is not None and selected_execution is current_execution
        else incoming
    )
    if "task_assets" in asset_owner:
        payload["task_assets"] = asset_owner["task_assets"]
    return freeze_json_dict(payload)
