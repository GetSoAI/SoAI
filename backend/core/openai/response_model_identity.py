"""SoAI - Client-facing OpenAI response model identity [backend/core/openai/response_model_identity.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.serialization.json import serialize_json_compact_stable_strict
from core.streaming.sse_frames import extract_sse_data_payload_text
from core.types.json import JSONDict

__all__ = ("normalize_response_frame_model_identity", "normalize_response_model_identity")


def normalize_response_model_identity(payload: JSONDict, model: str | None) -> JSONDict:
    if not model:
        return payload
    normalized = payload
    if isinstance(payload.get("model"), str) and payload["model"] != model:
        normalized = {**payload, "model": model}
    response = payload.get("response")
    if (
        isinstance(response, dict)
        and isinstance(response.get("model"), str)
        and response["model"] != model
    ):
        normalized = {**normalized, "response": {**response, "model": model}}
    return normalized


def normalize_response_frame_model_identity(
    frame: str,
    model: str | None,
    payloads: tuple[JSONDict, ...],
) -> tuple[str, tuple[JSONDict, ...]]:
    if not model or not payloads:
        return frame, payloads
    payload = payloads[0]
    normalized = normalize_response_model_identity(payload, model)
    if normalized is payload:
        return frame, payloads
    serialized = serialize_json_compact_stable_strict(normalized)
    lines: list[str] = []
    data_written = False
    for line in frame.removesuffix("\n").split("\n"):
        if extract_sse_data_payload_text(line) is None:
            lines.append(line)
        elif not data_written:
            lines.append(f"data: {serialized}")
            data_written = True
    lines.append("")
    return "\n".join(lines), (normalized,)
