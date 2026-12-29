"""SoAI - Stream index and durable tool identity association [backend/core/openai/stream_transcript/tool_call_identity.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.openai.stream_transcript.retention_budget import OpenAIStreamRetentionBudget

__all__ = ("OpenAIStreamToolCallIdentity",)


class OpenAIStreamToolCallIdentity:
    def __init__(self, retention: OpenAIStreamRetentionBudget) -> None:
        self._call_id_by_stream_index: dict[int, str] = {}
        self._retained_stream_indexes: set[int] = set()
        self._retention = retention

    def resolve(self, call_id: str | None, call_index: int | None) -> str | None:
        if call_id:
            return call_id
        return self._call_id_by_stream_index.get(call_index) if call_index is not None else None

    def record(self, call_id: str | None, call_index: int | None) -> None:
        if call_index is not None and call_index not in self._retained_stream_indexes:
            self._retention.reserve_json(call_index)
            self._retained_stream_indexes.add(call_index)
        if call_id and call_index is not None and call_index not in self._call_id_by_stream_index:
            self._call_id_by_stream_index[call_index] = call_id
