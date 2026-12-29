"""SoAI - Shared exact image prompt budget requests and validation [backend/orchestrator/execution/image_prompt_budgets.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from core.errors.exceptions import ModelOutputContractError, ValidationError
from core.errors.payload import ErrorPublicPayload
from core.errors.public_projection import apply_public_error_payload
from core.media.image_contracts import (
    IMAGE_REQUEST_PARAMETER_ROLES,
    ImageOperationDescriptor,
    ImageTokenizerBudget,
)
from core.media.image_request_errors import (
    build_image_request_validation_error,
    build_image_service_unavailable_error,
)
from core.plugins.prompt_token_counting import parse_plugin_prompt_token_count_result
from core.types.json import JSONDict, JSONValue, is_json_dict

__all__ = ("ImagePromptCount", "build_image_prompt_counts", "validate_image_prompt_count")


@dataclass(frozen=True, slots=True)
class ImagePromptCount:
    budget: ImageTokenizerBudget
    role: Literal["positive", "negative"]
    text: str
    limit: int

    @property
    def param(self) -> str:
        return "prompt" if self.role == "positive" else "negative_prompt"

    def to_payload(
        self,
        operation: ImageOperationDescriptor,
        source_model_id: str,
        *,
        runtime: Literal["warm", "cold"],
        inputs: JSONDict,
    ) -> JSONDict:
        payload: JSONDict = {
            "_request_type": operation.operation,
            "model": source_model_id,
            "_image_prompt": {
                "tokenizer": self.budget.tokenizer,
                "role": self.role,
                "text": self.text,
                "runtime": runtime,
            },
        }
        for field in (
            "images",
            "mask",
            "_image_input_content",
            *(field for field, _role in IMAGE_REQUEST_PARAMETER_ROLES),
        ):
            if field in inputs:
                payload[field] = inputs[field]
        return payload


def _prompt_text(payload: JSONDict, field: str) -> str:
    value = payload.get(field)
    return value if isinstance(value, str) else ""


def build_image_prompt_counts(
    operation: ImageOperationDescriptor, payload: JSONDict
) -> tuple[ImagePromptCount, ...]:
    if operation.prompt.semantics == "none":
        return ()
    counts: dict[tuple[str, str, str], ImagePromptCount] = {}
    for budget in operation.prompt.tokenizers:
        prompts: list[tuple[Literal["positive", "negative"], str, int]] = [
            ("positive", _prompt_text(payload, "prompt"), budget.positive_tokens)
        ]
        if budget.negative_tokens is not None:
            prompts.append(
                ("negative", _prompt_text(payload, "negative_prompt"), budget.negative_tokens)
            )
        for role, text, limit in prompts:
            prompt_key = (budget.tokenizer, role, text)
            if prompt_key not in counts:
                counts[prompt_key] = ImagePromptCount(budget, role, text, limit)
    return tuple(counts.values())


def validate_image_prompt_count(count: ImagePromptCount, response: JSONValue) -> None:
    try:
        if not is_json_dict(response):
            raise ValidationError("The image backend returned a malformed tokenizer response.")
        counted = parse_plugin_prompt_token_count_result(response)
    except ValidationError as exception:
        raise _invalid_prompt_count(
            count, "The image backend returned an invalid prompt token count.", cause=exception
        ) from exception
    if counted.tokenizer_id is not None and counted.tokenizer_id != count.budget.tokenizer:
        raise _invalid_prompt_count(
            count, "The image backend counted the prompt with a different tokenizer."
        )
    if counted.precision != "exact" or counted.prompt_tokens is None:
        raise build_image_service_unavailable_error(
            "The image backend could not verify the prompt with its declared tokenizer. Update the plugin or select another qualified image model.",
            param=count.param,
            reason="image_tokenizer_unavailable",
        )
    if counted.prompt_tokens > count.limit:
        label = "prompt" if count.role == "positive" else "negative prompt"
        raise build_image_request_validation_error(
            f"The {label} uses {counted.prompt_tokens} tokens, but this model accepts at most {count.limit}. Shorten it and submit again.",
            param=count.param,
            reason="image_prompt_too_long",
            details={
                "actual_tokens": counted.prompt_tokens,
                "token_limit": count.limit,
                "tokenizer": count.budget.tokenizer,
                "field": count.param,
            },
        )


def _invalid_prompt_count(
    count: ImagePromptCount, message: str, *, cause: ValidationError | None = None
) -> ModelOutputContractError:
    failure = ModelOutputContractError(message, cause=cause)
    apply_public_error_payload(
        failure,
        ErrorPublicPayload(
            code=failure.code,
            message=f"{message} Update the plugin or select another qualified image model.",
            param=count.param,
            details={"reason": "image_tokenizer_unavailable"},
            http_status=failure.http_status,
        ),
    )
    return failure
