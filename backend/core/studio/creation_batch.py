"""SoAI - Shared Studio creation batch validation [backend/core/studio/creation_batch.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Iterable

from core.errors.exceptions import ValidationError
from core.media.image_request_errors import build_image_request_validation_error
from core.tasks.identifiers import require_task_id
from core.types.json import JSONValue
from core.validation.strings import require_canonical_trimmed_json_text

__all__ = (
    "STUDIO_CREATION_BATCH_BODY_LIMIT_BYTES",
    "read_studio_batch_task_id",
    "require_studio_batch_items",
    "require_distinct_studio_creation_ids",
)

STUDIO_CREATION_BATCH_LIMIT = 50
STUDIO_CREATION_BATCH_BODY_LIMIT_BYTES = 65_536


def require_studio_batch_items(value: JSONValue, *, param: str, label: str) -> list[JSONValue]:
    if not isinstance(value, list) or not 1 <= len(value) <= STUDIO_CREATION_BATCH_LIMIT:
        raise build_image_request_validation_error(
            f"Select 1 to {STUDIO_CREATION_BATCH_LIMIT} {label} at a time.",
            param=param,
            reason="studio_batch_size_invalid",
            details={"maximum": STUDIO_CREATION_BATCH_LIMIT},
        )
    return value


def read_studio_batch_task_id(value: JSONValue, *, param: str) -> str:
    try:
        return require_task_id(
            require_canonical_trimmed_json_text(
                value, error_message="Studio task IDs must be canonical strings."
            ),
            error_message="Studio task IDs must be canonical strings.",
        )
    except ValidationError as exception:
        raise build_image_request_validation_error(
            "Each Studio task ID must be a canonical string.",
            param=param,
            reason="studio_task_id_invalid",
        ) from exception


def require_distinct_studio_creation_ids(
    task_ids: Iterable[str], *, param: str, message: str
) -> None:
    seen: set[str] = set()
    for task_id in task_ids:
        if task_id in seen:
            raise build_image_request_validation_error(
                message, param=param, reason="studio_task_id_duplicate"
            )
        seen.add(task_id)
