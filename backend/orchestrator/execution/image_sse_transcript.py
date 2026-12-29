"""SoAI - Streaming image SSE transcript for final payload persistence [backend/orchestrator/execution/image_sse_transcript.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from core.types.json import JSONDict

__all__ = ("ImageSSETranscript",)


class ImageSSETranscript:
    def __init__(self) -> None:
        self._last_payload_with_data: JSONDict | None = None

    def build_result_payload(self) -> JSONDict | None:
        if self._last_payload_with_data is None:
            return None
        return dict(self._last_payload_with_data)

    def consume_payloads(self, payloads: tuple[JSONDict, ...]) -> None:
        for payload in payloads:
            data_value = payload.get("data")
            if isinstance(data_value, list):
                self._last_payload_with_data = payload
