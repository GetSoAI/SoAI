"""SoAI - Canonical Studio generation titles [backend/core/studio/title.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from unicodedata import category

from core.errors.exceptions import ValidationError
from core.media.image_request_errors import build_image_request_validation_error
from core.studio.creation_batch import (
    read_studio_batch_task_id,
    require_distinct_studio_creation_ids,
    require_studio_batch_items,
)
from core.types.json import JSONDict, JSONValue, is_json_dict
from core.validation.strict_numbers import require_non_negative_int_strict

__all__ = (
    "StudioTitleEdit",
    "normalize_studio_title",
    "read_studio_title_edit",
    "read_studio_title_edits",
)

_WEB_TITLE_WHITESPACE = " \t\n\r\f\v                 　﻿"


def normalize_studio_title(value: JSONValue) -> str | None:
    title = value.strip(_WEB_TITLE_WHITESPACE) if isinstance(value, str) else ""
    if not 1 <= len(title) <= 50 or any(
        category(character) in {"Cc", "Cs", "Zl", "Zp"} for character in title
    ):
        return None
    return title


@dataclass(frozen=True, slots=True)
class StudioTitleEdit:
    task_id: str
    title: str
    expected_revision: int


def read_studio_title_edit(
    task_id: str, title: JSONValue, expected_revision: JSONValue, *, param_prefix: str = ""
) -> StudioTitleEdit:
    normalized = normalize_studio_title(title)
    if normalized is None:
        raise build_image_request_validation_error(
            "Enter a single-line generation title of 1 to 50 characters.",
            param=f"{param_prefix}title",
            reason="studio_title_invalid",
        )
    try:
        revision = require_non_negative_int_strict(
            expected_revision,
            error_message="Studio title revision must be a nonnegative integer.",
        )
    except ValidationError as exception:
        raise build_image_request_validation_error(
            "Studio title revision must be a nonnegative integer.",
            param=f"{param_prefix}expected_title_revision",
            reason="studio_title_revision_invalid",
        ) from exception
    return StudioTitleEdit(task_id, normalized, revision)


def read_studio_title_edits(payload: JSONDict) -> tuple[StudioTitleEdit, ...]:
    if set(payload) != {"items"}:
        raise build_image_request_validation_error(
            "Studio title edits require exactly items.",
            param="items",
            reason="studio_title_fields_invalid",
        )
    edits: list[StudioTitleEdit] = []
    for position, item in enumerate(
        require_studio_batch_items(payload["items"], param="items", label="titles")
    ):
        prefix = f"items[{position}]."
        if not is_json_dict(item) or set(item) != {"task_id", "title", "expected_title_revision"}:
            raise build_image_request_validation_error(
                "Each title edit requires exactly task_id, title and expected_title_revision.",
                param=f"items[{position}]",
                reason="studio_title_fields_invalid",
            )
        edits.append(
            read_studio_title_edit(
                read_studio_batch_task_id(item["task_id"], param=f"{prefix}task_id"),
                item["title"],
                item["expected_title_revision"],
                param_prefix=prefix,
            )
        )
    require_distinct_studio_creation_ids(
        (edit.task_id for edit in edits),
        param="items",
        message="Each Studio creation can appear only once in a title edit.",
    )
    return tuple(edits)
