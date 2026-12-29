"""SoAI - Incremental Responses projection for Chat execution [backend/core/openai/responses_chat_projection.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from core.errors.exceptions import ModelOutputContractError, StateError
from core.openai.openai_error_objects import extract_openai_sse_error_from_payloads
from core.openai.openai_sse_error_escalation import raise_openai_streaming_error
from core.openai.responses_chat_result import project_responses_result_to_chat
from core.openai.responses_chat_text import ResponsesChatText
from core.openai.responses_provider_events import (
    ResponsesProviderStreamError,
    decode_responses_provider_frame,
)
from core.openai.responses_stream_transcript import ResponsesStreamTranscript
from core.openai.sse_events import format_openai_sse_bytes
from core.openai.sse_frame_accumulator import OpenAISSEFrameAccumulator
from core.openai.sse_frames import sse_done_chunk, sse_keepalive_chunk
from core.runtime.soai_identifiers import create_prefixed_hex_id
from core.timing.epoch import epoch_seconds
from core.types.json import JSONDict, JSONValue
from core.types.json_value import copy_json_value, require_json_dict_list
from core.validation.integers import is_strict_int
from core.validation.strict_numbers import coerce_optional_non_negative_int_strict

if TYPE_CHECKING:
    from collections.abc import Iterator

    from core.streaming.stream_chunk import StreamChunk

__all__ = ("ResponsesChatProjection",)


@dataclass(slots=True)
class _FunctionProjection:
    item_id: str
    call_id: str
    name: str
    index: int
    fragments: list[str] = field(default_factory=list[str])


class ResponsesChatProjection:
    def __init__(
        self, *, model: str, provider_id: str | None = None, conversation_commentary: bool = False
    ) -> None:
        self.accepted = False
        self.native_response: JSONDict | None = None
        self.chat_result: JSONDict | None = None
        self._model = model
        self._provider_id = provider_id
        self._created = int(epoch_seconds())
        self._result_id = create_prefixed_hex_id("chatcmpl", separator="-")
        self.transcript = ResponsesStreamTranscript(
            response_id=self._result_id,
            model=model,
            created_at=self._created,
        )
        self._frames = OpenAISSEFrameAccumulator()
        self._functions: dict[str, _FunctionProjection] = {}
        self._function_items: dict[str, _FunctionProjection] = {}
        self._text = ResponsesChatText(
            commentary_stream_id=self._result_id if conversation_commentary else None
        )
        self._deferred_function_events: list[JSONDict] = []
        self._role_sent = False

    def feed(self, chunk: StreamChunk) -> Iterator[bytes]:
        if self.chat_result is not None:
            return
        try:
            for frame in self._frames.iter_frames(chunk):
                if frame.lstrip().startswith(":") and "\ndata:" not in frame:
                    yield sse_keepalive_chunk()
                    continue
                try:
                    decoded = decode_responses_provider_frame(frame)
                except ResponsesProviderStreamError as exception:
                    raise ModelOutputContractError(
                        str(exception),
                        details={"failure_type": "malformed_provider_stream"},
                        cause=exception,
                    ) from exception
                if decoded.done_observed:
                    raise ModelOutputContractError(
                        "Provider ended the Responses stream without a terminal response event."
                    )
                for payload in decoded.payloads:
                    if payload.get("type") != "error" and str(payload.get("type", "")).startswith(
                        "response."
                    ):
                        self.accepted = True
                    parsed_error = extract_openai_sse_error_from_payloads((payload,))
                    if parsed_error is not None:
                        raise_openai_streaming_error(
                            parsed_error,
                            operation="core.openai.responses_chat_projection",
                            provider_id=self._provider_id,
                        )
                    normalized = self.transcript.consume_payload(payload)
                    yield from self._project_event(normalized)
                    if self.transcript.terminal_observed:
                        return
        except ResponsesProviderStreamError as exception:
            raise ModelOutputContractError(
                str(exception),
                cause=exception,
            ) from exception

    def finalize(self) -> JSONDict:
        if not self.transcript.terminal_observed or self.chat_result is None:
            self._frames.finalize()
            raise ModelOutputContractError(
                "Responses stream ended without a terminal response event."
            )
        return self.chat_result

    def _chunk(self, delta: JSONDict, *, finish_reason: JSONValue = None) -> bytes:
        return format_openai_sse_bytes(
            {
                "id": self._result_id,
                "object": "chat.completion.chunk",
                "created": self._created,
                "model": self._model,
                "choices": [{"index": 0, "delta": delta, "finish_reason": finish_reason}],
            }
        )

    def _project_event(self, payload: JSONDict) -> list[bytes]:
        chunks: list[bytes] = []
        if not self._role_sent:
            response = payload.get("response")
            if isinstance(response, dict):
                created = response.get("created_at")
                if is_strict_int(created):
                    self._created = created
            chunks.append(self._chunk({"role": "assistant"}))
            self._role_sent = True
        chunks.extend(self._chunk(delta) for delta in self._text.observe(payload))
        if self._deferred_function_events or self._is_function_event(payload):
            if self._is_function_event(payload):
                self._deferred_function_events.append(payload)
            chunks.extend(self._drain_function_events())
        if self.transcript.terminal_observed:
            native_response = self.transcript.finalize()
            terminal_response = payload.get("response")
            if isinstance(terminal_response, dict) and isinstance(
                terminal_output := terminal_response.get("output"), list
            ):
                native_response["output"] = copy_json_value(terminal_output)
                output_indexes = tuple(range(len(terminal_output)))
            else:
                output_indexes = self.transcript.output_indexes
            output = require_json_dict_list(
                native_response.get("output"), label="Native Responses output"
            )
            for index, item in zip(output_indexes, output, strict=True):
                self._text.observe_item(index, item)
            native_response["output"] = list(output)
            commentary = self._text.commentary_indexes()
            chat_result = project_responses_result_to_chat(
                native_response,
                commentary_positions=frozenset(
                    position for position, index in enumerate(output_indexes) if index in commentary
                ),
            )
            chunks.extend(self._finish_projection(chat_result, native_response, output_indexes))
            self.native_response = native_response
            self.chat_result = chat_result
        return chunks

    @staticmethod
    def _is_function_event(payload: JSONDict) -> bool:
        event_type = payload.get("type")
        item = payload.get("item")
        return event_type == "response.function_call_arguments.delta" or (
            event_type == "response.output_item.added"
            and isinstance(item, dict)
            and item.get("type") == "function_call"
        )

    def _drain_function_events(self, *, terminal: bool = False) -> Iterator[bytes]:
        for position, event in enumerate(self._deferred_function_events):
            index = coerce_optional_non_negative_int_strict(event.get("output_index")) or 0
            if not terminal and self._text.precedes_function(index):
                del self._deferred_function_events[:position]
                return
            yield from self._project_function_event(event)
        self._deferred_function_events.clear()

    def _project_function_event(self, payload: JSONDict) -> Iterator[bytes]:
        event_type = payload.get("type")
        if event_type == "response.output_item.added":
            item = payload.get("item")
            if isinstance(item, dict) and item.get("type") == "function_call":
                yield from self._start_function(item)
        elif event_type == "response.function_call_arguments.delta":
            item_id = payload.get("item_id")
            function = self._function_items.get(item_id) if isinstance(item_id, str) else None
            if function is None:
                raise ModelOutputContractError(
                    "Responses function delta has no established identity."
                )
            delta = payload.get("delta")
            if not isinstance(delta, str):
                raise ModelOutputContractError("Responses function argument delta is malformed.")
            function.fragments.append(delta)
            yield self._chunk(
                {"tool_calls": [{"index": function.index, "function": {"arguments": delta}}]}
            )

    def _start_function(self, item: JSONDict) -> list[bytes]:
        item_id, call_id, name = item.get("id"), item.get("call_id"), item.get("name")
        if (
            not isinstance(item_id, str)
            or not isinstance(call_id, str)
            or not isinstance(name, str)
        ):
            raise ModelOutputContractError("Responses function call has an invalid identity.")
        if not item_id or not call_id or not name:
            raise ModelOutputContractError("Responses function call has an invalid identity.")
        if item_id in self._function_items or call_id in self._functions:
            raise ModelOutputContractError("Responses function call identity is duplicated.")
        function = _FunctionProjection(
            item_id=item_id, call_id=call_id, name=name, index=len(self._functions)
        )
        self._functions[call_id] = function
        self._function_items[item_id] = function
        arguments = item.get("arguments", "")
        if not isinstance(arguments, str):
            raise ModelOutputContractError("Responses function arguments are malformed.")
        function.fragments.append(arguments)
        return [
            self._chunk(
                {
                    "tool_calls": [
                        {
                            "index": function.index,
                            "id": call_id,
                            "type": "function",
                            "function": {"name": name, "arguments": arguments},
                        }
                    ]
                }
            )
        ]

    def _finish_projection(
        self, result: JSONDict, native_response: JSONDict, output_indexes: tuple[int, ...]
    ) -> list[bytes]:
        choices = require_json_dict_list(result.get("choices"), label="Chat choices")
        message = choices[0].get("message")
        if not isinstance(message, dict):
            raise StateError("Projected Chat result has no assistant message.")
        native_output = require_json_dict_list(
            native_response.get("output"),
            label="Native Responses output",
        )
        if len(output_indexes) != len(native_output):
            raise ModelOutputContractError("Responses terminal output indexes are inconsistent.")
        indexed_output = dict(zip(output_indexes, native_output, strict=True))
        chunks = [self._chunk(delta) for delta in self._text.finish(message, indexed_output)]
        chunks.extend(self._drain_function_events(terminal=True))
        native_functions = {
            item["call_id"]: item
            for item in native_output
            if item.get("type") == "function_call" and isinstance(item.get("call_id"), str)
        }
        terminal_call_ids: set[str] = set()
        tools = message.get("tool_calls")
        if isinstance(tools, list):
            for tool in tools:
                if not isinstance(tool, dict):
                    raise StateError("Projected Chat tool call is malformed.")
                call_id = tool.get("id")
                if not isinstance(call_id, str):
                    raise StateError("Projected Chat function has no identity.")
                terminal_call_ids.add(call_id)
                function = self._functions.get(call_id)
                definition = tool.get("function")
                if not isinstance(definition, dict):
                    raise StateError("Projected Chat function is malformed.")
                if function is None:
                    chunks.extend(self._start_function(native_functions[call_id]))
                    continue
                if definition.get("name") != function.name:
                    raise ModelOutputContractError("Responses terminal function identity changed.")
                arguments = definition.get("arguments")
                previous_arguments = "".join(function.fragments)
                if not isinstance(arguments, str) or not arguments.startswith(previous_arguments):
                    raise ModelOutputContractError(
                        "Responses terminal arguments conflict with streamed output."
                    )
                if len(arguments) > len(previous_arguments):
                    chunks.append(
                        self._chunk(
                            {
                                "tool_calls": [
                                    {
                                        "index": function.index,
                                        "function": {
                                            "arguments": arguments[len(previous_arguments) :]
                                        },
                                    }
                                ]
                            }
                        )
                    )
        if set(self._functions) != terminal_call_ids:
            raise ModelOutputContractError(
                "Responses terminal function calls conflict with streamed output."
            )
        chunks.append(self._chunk({}, finish_reason=choices[0].get("finish_reason")))
        if "usage" in result:
            chunks.append(
                format_openai_sse_bytes(
                    {
                        "id": self._result_id,
                        "object": "chat.completion.chunk",
                        "created": self._created,
                        "model": self._model,
                        "choices": [],
                        "usage": result["usage"],
                    }
                )
            )
        chunks.append(sse_done_chunk())
        return chunks
