"""SoAI - Private Responses commentary in conversation streams [backend/core/openai/responses_commentary.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from core.errors.exceptions import ModelOutputContractError
from core.types.json import JSONDict

__all__ = ("RESPONSES_COMMENTARY_FIELD", "ResponsesCommentary", "read_responses_commentary")

RESPONSES_COMMENTARY_FIELD: Final = "_soai_responses_commentary"


@dataclass(frozen=True, slots=True)
class ResponsesCommentary:
    item_id: str
    text: str
    finished: bool
    complete: bool

    def to_delta(self) -> JSONDict:
        return {
            RESPONSES_COMMENTARY_FIELD: {
                "item_id": self.item_id,
                "text": self.text,
                "finished": self.finished,
                "complete": self.complete,
            },
        }


def read_responses_commentary(delta: JSONDict) -> ResponsesCommentary | None:
    if RESPONSES_COMMENTARY_FIELD not in delta:
        return None
    value = delta[RESPONSES_COMMENTARY_FIELD]
    if isinstance(value, dict):
        item_id = value.get("item_id")
        text = value.get("text")
        finished = value.get("finished")
        complete = value.get("complete")
        if isinstance(item_id, str) and item_id and isinstance(text, str):
            if isinstance(finished, bool) and isinstance(complete, bool):
                if finished or (text and not complete):
                    return ResponsesCommentary(item_id, text, finished, complete)
    raise ModelOutputContractError("Responses commentary stream record is malformed.")
