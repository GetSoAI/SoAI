"""SoAI - Translation batch capacity planning [backend/features/translation/batch_planning.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING

from core.errors.exceptions import ValidationError
from core.openai.chat_template_role_policy import (
    prepare_openai_request_for_chat_template_role_policy,
)
from core.openai.endpoint_request_contracts import OpenAIRequestBodyOperation
from core.openai.reasoning_effort_sanitization import without_saved_reasoning_effort
from core.openai.token_accounting import count_prompt_occupancy_async
from core.openai.upstream_request_payloads import shape_openai_upstream_request_body
from core.serialization.bounded_json import require_bounded_json_value
from core.serialization.json import serialize_json_compact_stable_strict
from core.translation.contracts import (
    MAX_BATCH_OUTPUT_TOKENS,
    MAX_BATCH_SOURCE_TOKENS,
    MAX_REQUEST_BYTES,
    MAX_SEGMENTS,
)
from core.translation.manifest import TranslationBatch
from core.translation.request_errors import build_translation_request_error
from features.translation.prompt_payloads import build_translation_payload
from features.translation.segmentation import (
    materialize_translation_segment,
    split_translation_source_unit,
)

if TYPE_CHECKING:
    from typing import Literal

    from core.models.model_context import ModelContext
    from core.openai.token_counter import PromptTokenCounter
    from core.translation.manifest import TranslationManifest
    from core.translation.segments import TranslationSegment, TranslationSourceUnit
    from core.types.json import JSONDict


__all__ = (
    "plan_translation_batches",
    "translation_context_margin",
    "validate_translation_payload_size",
)

_OUTPUT_RESERVE_TOKENS = 128


@dataclass(frozen=True, slots=True)
class _PayloadCapacity:
    prompt_tokens: int
    output_tokens: int


async def plan_translation_batches(
    counter: PromptTokenCounter,
    manifest: TranslationManifest,
    units: tuple[TranslationSourceUnit, ...],
    context: ModelContext,
    context_tokens: int,
) -> tuple[TranslationBatch, ...]:
    context_only = TranslationBatch((), _OUTPUT_RESERVE_TOKENS, 0, None)
    baseline = await _measure_payload_capacity(
        counter, manifest, context_only, context, context_tokens, repair=False
    )
    if baseline is None or baseline.output_tokens < _OUTPUT_RESERVE_TOKENS:
        raise build_translation_request_error(
            ValidationError(
                "The complete source exceeds the translator context. Shorten the text or select a larger context."
            ),
            reason="context_limit",
        )
    sources = {item.id: item.text for item in manifest.request.items}
    pending = deque(units)
    ready: list[TranslationBatch] = []
    current: TranslationBatch | None = None
    ordinal = 0
    while pending:
        if ordinal >= MAX_SEGMENTS:
            raise build_translation_request_error(
                ValidationError(
                    "The source requires too many translation segments. Split the request."
                )
            )
        unit = pending.popleft()
        segment = materialize_translation_segment(
            sources[unit.item_id], unit, token_prefix=manifest.token_prefix, ordinal=ordinal
        )
        segments = (segment,) if current is None else (*current.segments, segment)
        candidate = await _fit_batch(counter, manifest, segments, sources, context, context_tokens)
        if candidate is not None:
            ordinal += 1
            current = candidate
            continue
        if current is not None:
            ready.append(current)
            current = None
            pending.appendleft(unit)
            continue
        try:
            smaller = split_translation_source_unit(sources[unit.item_id], unit)
        except ValidationError as exception:
            raise build_translation_request_error(exception, reason="output_limit") from exception
        pending.extendleft(reversed(smaller))
    if current is not None:
        ready.append(current)
    return tuple(ready)


async def _fit_batch(
    counter: PromptTokenCounter,
    manifest: TranslationManifest,
    segments: tuple[TranslationSegment, ...],
    sources: dict[str, str],
    context: ModelContext,
    context_tokens: int,
) -> TranslationBatch | None:
    if len(segments) > 1:
        return None
    source_text = "\n".join(
        sources[segment.item_id][segment.span.start : segment.span.end] for segment in segments
    )
    occupancy = await count_prompt_occupancy_async(
        prompt_token_counter=counter,
        request_payload={
            "model": context.source_model_id,
            "messages": [{"role": "user", "content": source_text}],
        },
    )
    if occupancy.capped or occupancy.prompt_tokens > MAX_BATCH_SOURCE_TOKENS:
        return None
    echo = serialize_json_compact_stable_strict(
        {"segments": [{"id": segment.id, "text": segment.text} for segment in segments]},
        ensure_ascii=False,
    )
    output_limit = min(MAX_BATCH_OUTPUT_TOKENS, context_tokens // 2)
    echo_tokens = await counter.run_blocking(
        partial(counter.count_text_tokens, model_name=context.source_model_id), echo
    )
    minimum_output = echo_tokens + _OUTPUT_RESERVE_TOKENS
    if minimum_output > output_limit:
        return None
    batch = TranslationBatch(segments, output_limit, 0, None)
    first = await _measure_payload_capacity(
        counter, manifest, batch, context, context_tokens, repair=False
    )
    if first is None or first.output_tokens < minimum_output:
        return None
    retry = await _measure_payload_capacity(
        counter, manifest, batch, context, context_tokens, repair=True
    )
    if retry is None or retry.output_tokens < minimum_output:
        return None
    return TranslationBatch(
        segments,
        min(output_limit, first.output_tokens, retry.output_tokens),
        first.prompt_tokens,
        retry.prompt_tokens,
    )


async def _measure_payload_capacity(
    counter: PromptTokenCounter,
    manifest: TranslationManifest,
    batch: TranslationBatch,
    context: ModelContext,
    context_tokens: int,
    *,
    repair: bool,
) -> _PayloadCapacity | None:
    payload, parameters = prepare_openai_request_for_chat_template_role_policy(
        request_json=build_translation_payload(manifest, batch, repair=repair),
        model_parameters=without_saved_reasoning_effort(context.parameters),
    )
    payload = shape_openai_upstream_request_body(
        operation=OpenAIRequestBodyOperation.CHAT_COMPLETIONS_CREATE,
        source_model_id=context.source_model_id,
        request_json=payload,
        model_parameters=parameters,
    ).payload
    await counter.run_blocking(validate_translation_payload_size, payload)
    occupancy = await count_prompt_occupancy_async(
        prompt_token_counter=counter, request_payload=payload
    )
    margin = translation_context_margin(context_tokens, occupancy.precision)
    if occupancy.capped:
        return None
    return _PayloadCapacity(
        occupancy.prompt_tokens, context_tokens - occupancy.prompt_tokens - margin
    )


def translation_context_margin(
    context_tokens: int, precision: Literal["exact", "estimated"]
) -> int:
    return max(128, (context_tokens + 9) // 10) if precision == "estimated" else 0


def validate_translation_payload_size(payload: JSONDict) -> None:
    try:
        require_bounded_json_value(
            payload,
            maximum_bytes=MAX_REQUEST_BYTES,
            public_message="The complete translation request is too large. Shorten the source.",
        )
    except ValidationError as exception:
        raise build_translation_request_error(exception, reason="payload_limit") from exception
