"""SoAI - Tool image payload traversal and inspection labels [backend/features/agent/runtime/tool_image_payloads.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass, field
from math import isfinite
from typing import TYPE_CHECKING

from core.agent.tool_call_fields import resolve_tool_call_name
from core.files.content_types import normalize_content_type
from core.media.vision_image_payload import vision_animation_coverage
from core.serialization.base64_values import encode_base64_ascii
from core.serialization.json import serialize_json_compact_stable_strict
from core.types.json import JSONDict, JSONValue
from core.validation.strings import coerce_trimmed_str_or_empty

if TYPE_CHECKING:
    from core.media.vision_image_contracts import PreparedVisionImage

__all__ = (
    "ToolImagePayload",
    "collect_tool_image_payloads_from_results",
    "build_tool_image_label_part",
    "build_tool_image_parts",
    "inspection_notice",
)


@dataclass(frozen=True, slots=True)
class ToolImagePayload:
    image_base64: str
    declared_content_type: str | None
    tool_name: str
    tool_call_id: str
    inspection: JSONDict = field(default_factory=dict[str, JSONValue])


def inspection_notice(payload: ToolImagePayload, reason: str) -> JSONDict:
    return {
        "type": "text",
        "text": f"Image from tool {payload.tool_name} (tool_call_id: {payload.tool_call_id}) was not included for visual inspection. {reason} For a saved image, call read_image with its studio_task identity from the tool result.",
    }


def collect_tool_image_payloads_from_results(
    tool_calls: list[JSONDict],
    tool_results: list[JSONValue],
) -> list[ToolImagePayload]:
    payloads: list[ToolImagePayload] = []
    for tool_call, tool_result in zip(tool_calls, tool_results, strict=False):
        _collect_tool_image_payloads(
            tool_result,
            payloads,
            tool_name=resolve_tool_call_name(tool_call),
            tool_call_id=coerce_trimmed_str_or_empty(tool_call.get("id")),
        )
    return payloads


def build_tool_image_label_part(payload: ToolImagePayload) -> JSONDict:
    return {
        "type": "text",
        "text": (
            f"Image returned by tool {payload.tool_name} (tool_call_id: {payload.tool_call_id})."
        ),
    }


def build_tool_image_parts(
    payload: ToolImagePayload, prepared: PreparedVisionImage
) -> list[JSONDict]:
    parts: list[JSONDict] = []
    coverage = vision_animation_coverage(prepared)
    for frame in prepared.frames:
        label = build_tool_image_label_part(payload)
        timing = {"timestamp_ms": frame.timestamp_ms, "duration_ms": frame.duration_ms}
        information: JSONDict = {
            "prepared_width": frame.geometry.width,
            "prepared_height": frame.geometry.height,
            "initial_encoding": frame.content_type,
            "transformations": list(frame.transformations),
        }
        if prepared.total_frames > 1:
            information.update(
                frame_index=frame.index,
                source_frame_count=prepared.total_frames,
                coverage=prepared.outcome,
                omitted_frame_indices=coverage["omitted_frame_indices"],
                failed_frame_indices=coverage["failed_frame_indices"],
                **timing,
            )
        if payload.inspection:
            information["tool_reported"] = payload.inspection
        label["text"] = (
            f"{label['text']} Preparation information: {serialize_json_compact_stable_strict(information)}"
        )
        parts.extend(
            [
                label,
                {
                    "type": "image_url",
                    "image_url": {
                        "url": f"data:{frame.content_type};base64,{encode_base64_ascii(frame.data)}"
                    },
                },
            ]
        )
    return parts


def _inspection_fields(value: JSONDict) -> JSONDict:
    result: JSONDict = {}
    for name in (
        "frame_index",
        "timestamp_ms",
        "duration_ms",
        "timestamp_seconds",
        "width",
        "height",
    ):
        entry = value.get(name)
        if (
            isinstance(entry, int | float)
            and not isinstance(entry, bool)
            and isfinite(entry)
            and 0 <= entry <= 1_000_000_000
        ):
            result[name] = entry
    return result


def _collect_tool_image_payloads(
    value: JSONValue,
    payloads: list[ToolImagePayload],
    *,
    tool_name: str,
    tool_call_id: str,
) -> None:
    if isinstance(value, list):
        for item in value:
            _collect_tool_image_payloads(
                item,
                payloads,
                tool_name=tool_name,
                tool_call_id=tool_call_id,
            )
        return
    if not isinstance(value, dict):
        return
    image_base64 = value.get("image_base64")
    if isinstance(image_base64, str) and image_base64.strip():
        payloads.append(
            ToolImagePayload(
                image_base64=image_base64.strip(),
                declared_content_type=_resolve_declared_content_type(value),
                tool_name=tool_name,
                tool_call_id=tool_call_id,
                inspection=_inspection_fields(value),
            ),
        )
    for key in sorted(value.keys()):
        if key == "image_base64":
            continue
        _collect_tool_image_payloads(
            value.get(key),
            payloads,
            tool_name=tool_name,
            tool_call_id=tool_call_id,
        )


def _resolve_declared_content_type(value: JSONDict) -> str | None:
    for key in ("content_type", "mime_type", "mime", "media_type"):
        raw = value.get(key)
        if isinstance(raw, str) and raw.strip():
            normalized = normalize_content_type(raw)
            return normalized or None
    return None
