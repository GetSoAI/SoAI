"""SoAI - Task API response models [backend/core/tasks/api_models.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from pydantic import BaseModel, Field, ValidationInfo, ValidatorFunctionWrapHandler, field_validator
from pydantic.types import JsonValue

from core.tasks.metadata_json import restore_calculator_task_decimal_tokens
from core.tasks.type_catalog import TASK_TYPE_MCP_TOOL_CALL
from core.types.json import JSONValue, is_json_dict

__all__ = ("TaskQueryResponse",)


class TaskQueryResponse(BaseModel):
    task_id: str
    task_type: str
    status: str
    user_id: int
    owner_id: str
    owner_type: str
    created_at_ms: int
    updated_at_ms: int
    completed_at_ms: int | None = None
    progress_current: int | None = None
    progress_total: int | None = None
    progress_percent: float | None = None
    status_message: str | None = None
    metadata: dict[str, JsonValue] = Field(default_factory=dict[str, JsonValue])
    result: dict[str, JsonValue] | None = None
    error_code: int | None = None
    error_type: str | None = None
    error_message: str | None = None

    @field_validator("metadata", mode="wrap")
    @classmethod
    def preserve_calculator_numbers(
        cls,
        value: JSONValue,
        handler: ValidatorFunctionWrapHandler,
        info: ValidationInfo[JSONValue],
    ) -> dict[str, JsonValue]:
        validated: dict[str, JsonValue] = handler(value)
        task_type = info.data.get("task_type")
        if task_type == TASK_TYPE_MCP_TOOL_CALL and is_json_dict(value):
            restore_calculator_task_decimal_tokens(validated, value, task_type=task_type)
        return validated
