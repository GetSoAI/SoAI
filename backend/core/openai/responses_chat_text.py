"""SoAI - Ordered Responses text projection for append-only Chat deltas [backend/core/openai/responses_chat_text.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from core.errors.exceptions import ModelOutputContractError
from core.openai.responses_commentary import ResponsesCommentary
from core.types.json import JSONDict
from core.validation.strict_numbers import coerce_optional_non_negative_int_strict

if TYPE_CHECKING:
    from collections.abc import Iterator

    type _PartKey = tuple[str, int, str]

__all__ = ("ResponsesChatText", "iter_responses_chat_text")

_CHAT_TEXT_FIELDS = ("content", "reasoning_content", "refusal")


def iter_responses_chat_text(item: JSONDict) -> Iterator[tuple[_PartKey, str]]:
    if item.get("type") not in ("message", "reasoning"):
        return
    fields = {
        "output_text": "content",
        "reasoning_text": "reasoning_content",
        "summary_text": "reasoning_content",
        "refusal": "refusal",
    }
    for section in ("content", "summary"):
        parts = item.get(section)
        if not isinstance(parts, list):
            continue
        for index, part in enumerate(parts):
            if not isinstance(part, dict):
                raise ModelOutputContractError("Responses content part is malformed.")
            part_type = part.get("type")
            if not isinstance(part_type, str) or part_type not in fields:
                continue
            text = part.get("refusal" if part_type == "refusal" else "text")
            if isinstance(text, str):
                yield (section, index, fields[part_type]), text


@dataclass(slots=True)
class _TextPart:
    fragments: list[str] = field(default_factory=list[str])
    sent_fragments: int = 0
    sent_characters: int = 0


class ResponsesChatText:
    def __init__(self, *, commentary_stream_id: str | None = None) -> None:
        self._next_item = 0
        self._parts: dict[int, dict[_PartKey, _TextPart]] = {}
        self._completed: dict[int, JSONDict] = {}
        self._sent: dict[str, list[str]] = {field_name: [] for field_name in _CHAT_TEXT_FIELDS}
        self._commentary_stream_id = commentary_stream_id
        self._commentary: dict[int, str] = {}
        self._ordinary_content: set[int] = set()
        self._last_function_index = -1

    def observe_item(self, index: int, item: JSONDict) -> None:
        if self._commentary_stream_id is None:
            return
        if item.get("type") == "function_call":
            self._last_function_index = max(self._last_function_index, index)
        if item.get("type") != "message":
            return
        phase = item.get("phase")
        item_id = item.get("id")
        established = self._commentary.get(index)
        if established is not None:
            if item_id != established or phase not in (None, "commentary"):
                raise ModelOutputContractError("Responses commentary item identity changed.")
            item["phase"] = "commentary"
        elif (
            phase == "commentary"
            and item.get("role") == "assistant"
            and index not in self._ordinary_content
            and index >= self._next_item
            and index > self._last_function_index
        ):
            if not isinstance(item_id, str) or not item_id:
                raise ModelOutputContractError("Responses commentary item has no identity.")
            self._commentary[index] = item_id

    def commentary_indexes(self) -> frozenset[int]:
        return frozenset(self._commentary)

    def precedes_function(self, index: int) -> bool:
        return any(self._next_item <= position < index for position in self._commentary)

    def _commentary_delta(
        self, index: int, text: str, *, finished: bool = False, complete: bool = False
    ) -> JSONDict:
        return ResponsesCommentary(
            f"{self._commentary_stream_id}:{index}", text, finished, complete
        ).to_delta()

    def observe(self, payload: JSONDict) -> Iterator[JSONDict]:
        event_type = payload.get("type")
        if not isinstance(event_type, str):
            return
        item_index = coerce_optional_non_negative_int_strict(payload.get("output_index")) or 0
        if event_type in ("response.output_item.added", "response.output_item.done"):
            item = payload.get("item")
            if not isinstance(item, dict):
                return
            self.observe_item(item_index, item)
            if event_type == "response.output_item.done" and item_index >= self._next_item:
                self._completed[item_index] = item
                yield from self._flush_completed()
            return
        location = {
            "response.output_text.delta": ("content", "content_index", "content"),
            "response.reasoning_text.delta": ("content", "content_index", "reasoning_content"),
            "response.reasoning_summary_text.delta": (
                "summary",
                "summary_index",
                "reasoning_content",
            ),
            "response.refusal.delta": ("content", "content_index", "refusal"),
        }.get(event_type)
        if location is None:
            return
        section, index_field, field_name = location
        part_index = coerce_optional_non_negative_int_strict(payload.get(index_field)) or 0
        delta = payload.get("delta")
        if not isinstance(delta, str):
            raise ModelOutputContractError("Responses text delta is malformed.")
        if not delta:
            return
        if item_index < self._next_item or item_index in self._completed:
            raise ModelOutputContractError("Responses text delta followed output item completion.")
        key = (section, part_index, field_name)
        if item_index not in self._parts:
            self._parts[item_index] = {}
        parts = self._parts[item_index]
        part = parts.get(key)
        if part is None:
            part = _TextPart()
            parts[key] = part
        part.fragments.append(delta)
        if item_index == self._next_item and section == "content" and part_index == 0:
            text = "".join(part.fragments[part.sent_fragments :])
            part.sent_fragments = len(part.fragments)
            part.sent_characters += len(text)
            yield self._publish(item_index, field_name, text)

    def _flush_completed(self) -> Iterator[JSONDict]:
        while self._next_item in self._completed:
            item = self._completed[self._next_item]
            if item.get("type") == "message" and not isinstance(item.get("content"), list):
                return
            terminal_parts = dict(iter_responses_chat_text(item))
            observed = self._parts.get(self._next_item, {})
            if observed.keys() - terminal_parts.keys():
                return
            yield from self._flush_item(self._next_item, terminal_parts, item)
            del self._completed[self._next_item]
            self._next_item += 1

    def _flush_item(
        self, index: int, terminal_parts: dict[_PartKey, str], item: JSONDict
    ) -> Iterator[JSONDict]:
        observed = self._parts.get(index, {})
        self._validate_parts(observed, terminal_parts)
        for key, text in terminal_parts.items():
            part = observed.get(key)
            remainder = text[part.sent_characters :] if part is not None else text
            if remainder:
                yield self._publish(index, key[2], remainder)
        if index in self._commentary:
            yield self._commentary_delta(
                index, "", finished=True, complete=item.get("status") == "completed"
            )

    def _publish(self, index: int, field_name: str, text: str) -> JSONDict:
        if field_name == "content" and self._commentary_stream_id is not None:
            if index in self._commentary:
                return self._commentary_delta(index, text)
            self._ordinary_content.add(index)
        self._sent[field_name].append(text)
        return {field_name: text}

    @staticmethod
    def _validate_parts(observed: dict[_PartKey, _TextPart], terminal: dict[_PartKey, str]) -> None:
        for key, part in observed.items():
            resolved = terminal.get(key)
            if resolved is None or not resolved.startswith("".join(part.fragments)):
                raise ModelOutputContractError(
                    "Responses terminal text conflicts with streamed output."
                )

    def finish(self, message: JSONDict, output: dict[int, JSONDict]) -> Iterator[JSONDict]:
        for index, observed in self._parts.items():
            item = output.get(index)
            terminal_parts = dict(iter_responses_chat_text(item)) if item is not None else {}
            self._validate_parts(observed, terminal_parts)
        if self._commentary:
            for index in sorted(output):
                if index >= self._next_item:
                    item = output[index]
                    yield from self._flush_item(index, dict(iter_responses_chat_text(item)), item)
        for field_name, fragments in self._sent.items():
            final_text = message.get(field_name, "")
            if not isinstance(final_text, str):
                raise ModelOutputContractError("Responses final text is malformed.")
            previous = "".join(fragments)
            if not final_text.startswith(previous):
                raise ModelOutputContractError(
                    "Responses terminal text conflicts with streamed output."
                )
            if len(final_text) > len(previous):
                yield {field_name: final_text[len(previous) :]}
