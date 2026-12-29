"""SoAI - Owned translation result reconstruction [backend/core/translation/results.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.errors.exceptions import StateError, ValidationError
from core.serialization.bounded_json import require_bounded_json_value
from core.tasks.enums import TaskStatus
from core.translation.checkpoint import TranslationCheckpoint
from core.translation.contracts import MAX_RESULT_BYTES, TranslationItem, utf8_size
from core.translation.manifest import TranslationManifest, translation_fingerprint
from core.translation.provenance import TranslationInvocationProvenance
from core.translation.request_errors import build_translation_request_error
from core.translation.segments import TranslationSegment
from core.types.json import JSONDict, JSONValue
from core.types.json_value import require_json_dict, require_json_dict_list
from core.validation.integers import is_non_negative_strict_int

__all__ = (
    "build_owned_translation_result",
    "reconstruct_translation_item",
    "validate_owned_translation_result",
)


def reconstruct_translation_item(
    item: TranslationItem,
    segments: tuple[TranslationSegment, ...],
    translated: dict[str, str],
) -> str | None:
    if any(segment.id not in translated for segment in segments):
        return None
    output: list[str] = []
    start = 0
    for segment in segments:
        if segment.item_id != item.id or not start <= segment.span.start < segment.span.end <= len(
            item.text
        ):
            raise StateError("Translation manifest ranges are inconsistent.")
        output.extend((item.text[start : segment.span.start], translated[segment.id]))
        start = segment.span.end
    output.append(item.text[start:])
    result = "".join(output)
    if utf8_size(result, field="Reconstructed translation") > MAX_RESULT_BYTES:
        raise build_translation_request_error(
            ValidationError(
                "The reconstructed translation exceeds its output size limit. Split the source and retry."
            )
        )
    return result


def _segments_by_item(manifest: TranslationManifest) -> dict[str, list[TranslationSegment]]:
    segments: dict[str, list[TranslationSegment]] = {item.id: [] for item in manifest.request.items}
    for batch in manifest.batches:
        for segment in batch.segments:
            segments[segment.item_id].append(segment)
    return segments


def validate_owned_translation_result(
    manifest: TranslationManifest, value: JSONValue, status: TaskStatus
) -> JSONDict:
    result = require_json_dict(value, label="Translation result")
    if set(result) != {
        "outcome",
        "model",
        "source_language",
        "target_language",
        "items",
        "execution_provenance",
    } or (result["model"], result["source_language"], result["target_language"]) != (
        manifest.request.model,
        manifest.request.source_language,
        manifest.request.target_language,
    ):
        raise StateError("Translation result differs from its accepted request.")
    items = require_json_dict_list(result["items"], label="Translation result items")
    if tuple(item.get("id") for item in items) != tuple(item.id for item in manifest.request.items):
        raise StateError("Translation result item identities differ from its accepted source.")
    planned_segments = _segments_by_item(manifest)
    translated_count = 0
    for source, item in zip(manifest.request.items, items, strict=True):
        expected = tuple(planned_segments[source.id])
        segments = require_json_dict_list(item.get("segments"), label="Translation result segments")
        if set(item) not in ({"id", "segments"}, {"id", "segments", "translated_text"}) or len(
            segments
        ) != len(expected):
            raise StateError("Translation result has invalid item coverage.")
        translations: dict[str, str] = {}
        for planned, segment in zip(expected, segments, strict=True):
            state = segment.get("status")
            if (
                not is_non_negative_strict_int(segment.get("start"))
                or not is_non_negative_strict_int(segment.get("end"))
                or (segment.get("id"), segment.get("start"), segment.get("end"))
                != (
                    planned.id,
                    planned.span.start,
                    planned.span.end,
                )
            ):
                raise StateError("Translation result changed an accepted source range.")
            if state == "translated":
                text = segment.get("text")
                if (
                    set(segment) != {"id", "start", "end", "status", "text"}
                    or not isinstance(text, str)
                    or not text
                ):
                    raise StateError("Translation result has invalid translated text.")
                translations[planned.id] = text
                translated_count += 1
            elif state not in ("failed", "not_started") or set(segment) != {
                "id",
                "start",
                "end",
                "status",
            }:
                raise StateError("Translation result has invalid segment state.")
        reconstructed = reconstruct_translation_item(source, expected, translations)
        if ("translated_text" in item) != (reconstructed is not None) or item.get(
            "translated_text"
        ) != reconstructed:
            raise StateError("Translation result assembly differs from its validated segments.")
    outcome = (
        "complete"
        if status is TaskStatus.COMPLETED
        else (
            "cancelled"
            if status is TaskStatus.CANCELLED
            else "partial" if translated_count else "failed"
        )
    )
    if result["outcome"] != outcome or (
        status is TaskStatus.COMPLETED and any("translated_text" not in item for item in items)
    ):
        raise StateError("Translation result outcome differs from its retained coverage.")
    provenance = require_json_dict_list(
        result["execution_provenance"], label="Translation provenance"
    )
    if len(provenance) > 768 or (not manifest.batches and provenance):
        raise StateError("Translation result has invalid invocation provenance.")
    manifest_fingerprint = translation_fingerprint(manifest.to_dict()) if provenance else None
    for invocation in provenance:
        fields = {
            key: entry
            for key, entry in invocation.items()
            if key not in ("model", "provider", "prompt_fingerprint", "parameter_fingerprint")
        }
        TranslationInvocationProvenance.from_dict(fields)
        if (
            invocation.get("model"),
            invocation.get("provider"),
            invocation.get("prompt_fingerprint"),
            invocation.get("parameter_fingerprint"),
        ) != (
            manifest.binding.universal_id,
            manifest.binding.provider_id,
            manifest_fingerprint,
            manifest.binding.parameter_fingerprint,
        ):
            raise StateError("Translation provenance differs from its accepted binding.")
    require_bounded_json_value(
        result,
        maximum_bytes=MAX_RESULT_BYTES,
        public_message="The translation result exceeds its retained size limit. Split the source and retry.",
    )
    return result


def build_owned_translation_result(
    manifest: TranslationManifest,
    checkpoint: TranslationCheckpoint | None,
    status: TaskStatus,
    *,
    manifest_fingerprint: str | None = None,
) -> JSONDict:
    translations = (
        {segment.id: segment.text for segment in checkpoint.segments} if checkpoint else {}
    )
    failed_ids: set[str] = set(checkpoint.failed_ids) if checkpoint else set()
    if checkpoint is not None and checkpoint.calls > 0:
        failed_ids.update(
            segment.id for segment in manifest.batches[checkpoint.batch_index].segments
        )
    segments = _segments_by_item(manifest)
    if status is TaskStatus.COMPLETED:
        outcome = "complete"
    elif status is TaskStatus.CANCELLED:
        outcome = "cancelled"
    else:
        outcome = "partial" if translations else "failed"
    items: list[JSONValue] = []
    output_bytes = 0
    for item in manifest.request.items:
        item_segments = tuple(segments[item.id])
        projected: list[JSONValue] = []
        for segment in item_segments:
            text = translations.get(segment.id)
            segment_result: JSONDict = {
                "id": segment.id,
                "start": segment.span.start,
                "end": segment.span.end,
            }
            if text is not None:
                segment_result["status"] = "translated"
                segment_result["text"] = text
                output_bytes += utf8_size(text, field="Translated segment")
            else:
                segment_result["status"] = "failed" if segment.id in failed_ids else "not_started"
            projected.append(segment_result)
        translated_text = reconstruct_translation_item(item, item_segments, translations)
        item_result: JSONDict = {"id": item.id, "segments": projected}
        if translated_text is not None:
            item_result["translated_text"] = translated_text
            output_bytes += utf8_size(translated_text, field="Translated item")
        elif status is TaskStatus.COMPLETED:
            raise StateError("A complete translation cannot omit an item segment.")
        items.append(item_result)
    if output_bytes > MAX_RESULT_BYTES:
        raise build_translation_request_error(
            ValidationError(
                "The combined translation exceeds its output size limit. Split the source and retry."
            )
        )
    provenance = checkpoint.provenance if checkpoint is not None else ()
    if checkpoint is not None and checkpoint.may_have_executed:
        provenance = (
            *provenance,
            TranslationInvocationProvenance(
                checkpoint.batch_index,
                "unknown",
                None,
                None,
                None,
                None,
                None,
                response_observed=False,
            ),
        )
    if provenance and manifest_fingerprint is None:
        manifest_fingerprint = translation_fingerprint(manifest.to_dict())
    result: JSONDict = {
        "outcome": outcome,
        "model": manifest.request.model,
        "source_language": manifest.request.source_language,
        "target_language": manifest.request.target_language,
        "items": items,
        "execution_provenance": (
            [
                {
                    **invocation.to_dict(),
                    "model": manifest.binding.universal_id,
                    "provider": manifest.binding.provider_id,
                    "prompt_fingerprint": manifest_fingerprint,
                    "parameter_fingerprint": manifest.binding.parameter_fingerprint,
                }
                for invocation in provenance
            ]
            if checkpoint is not None
            else []
        ),
    }
    require_bounded_json_value(
        result,
        maximum_bytes=MAX_RESULT_BYTES,
        public_message="The complete translation result exceeds its output size limit. Split the source and retry.",
    )
    return result
