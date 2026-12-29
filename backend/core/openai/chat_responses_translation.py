"""SoAI - Faithful effective Chat body translation [backend/core/openai/chat_responses_translation.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from core.openai.output_token_cap import resolve_output_token_cap
from core.openai.payload_sanitization import sanitize_openai_request_messages
from core.openai.provider_replay import ProviderReplay
from core.openai.responses_events import build_response_reasoning_item
from core.openai.tool_call_stream_matching import source_has_reasoning
from core.types.json import JSONDict, JSONValue
from core.types.json_value import copy_json_dict

__all__ = ("ChatResponsesTranslation", "translate_effective_chat_body_to_responses")

_SHARED_FIELDS = frozenset(
    {
        "model",
        "metadata",
        "parallel_tool_calls",
        "prompt_cache_key",
        "prompt_cache_options",
        "prompt_cache_retention",
        "safety_identifier",
        "service_tier",
        "store",
        "stream",
        "temperature",
        "top_p",
        "user",
    }
)
_OUTPUT_OPTIONS = frozenset({"max_tokens", "max_completion_tokens", "stream_options"})
_TRANSLATED_FIELDS = frozenset(
    {
        "messages",
        "reasoning_effort",
        "response_format",
        "verbosity",
        "tools",
        "tool_choice",
    }
)
_NEUTRAL_ZERO_FIELDS = frozenset({"frequency_penalty", "presence_penalty", "top_logprobs"})
_SAMPLING_FIELDS = frozenset({"seed", "stop", "logit_bias", "logprobs", "n"})
_MESSAGE_FIELDS = frozenset({"role", "content", "tool_calls", "tool_call_id", "refusal"})


@dataclass(frozen=True, slots=True)
class ChatResponsesTranslation:
    body: JSONDict
    parameter_paths: dict[str, str]

    def caller_parameter(self, parameter: str) -> str:
        for source in sorted(self.parameter_paths, key=len, reverse=True):
            if parameter == source or parameter.startswith((f"{source}.", f"{source}[")):
                return self.parameter_paths[source] + parameter[len(source) :]
        return parameter


def translate_effective_chat_body_to_responses(
    body: JSONDict,
    *,
    provider_replays: Mapping[int, ProviderReplay] | None = None,
    for_token_count: bool = False,
) -> ChatResponsesTranslation | None:
    if for_token_count:
        body = {
            name: value
            for name, value in body.items()
            if name not in _OUTPUT_OPTIONS
            and name not in _NEUTRAL_ZERO_FIELDS
            and name not in _SAMPLING_FIELDS
        }
    source = copy_json_dict(body)
    for name, value in source.items():
        if name in _SHARED_FIELDS or name in _TRANSLATED_FIELDS or name in _OUTPUT_OPTIONS:
            continue
        if not _is_neutral_chat_field(name, value):
            return None
    paths = {
        "input": "messages",
        "reasoning": "reasoning_effort",
        "reasoning.effort": "reasoning_effort",
        "text.verbosity": "verbosity",
        "text.format": "response_format.json_schema",
        "text.format.type": "response_format.type",
        "tool_choice.name": "tool_choice.function.name",
    }
    messages = _translate_messages(
        source.get("messages"), provider_replays or {}, paths, for_token_count
    )
    if messages is None:
        return None
    translated: JSONDict = {name: value for name, value in source.items() if name in _SHARED_FIELDS}
    translated["input"] = messages
    if "store" not in translated:
        translated["store"] = False
    cap = resolve_output_token_cap(source)
    if cap is not None:
        translated["max_output_tokens"] = cap
        paths["max_output_tokens"] = next(
            name for name in ("max_completion_tokens", "max_tokens") if source.get(name) == cap
        )
    if "reasoning_effort" in source:
        translated["reasoning"] = {"effort": source["reasoning_effort"]}
    text: JSONDict = {}
    if "response_format" in source:
        text_format = _translate_response_format(source["response_format"])
        if text_format is None:
            return None
        text["format"] = text_format
    if "verbosity" in source:
        text["verbosity"] = source["verbosity"]
    if text:
        translated["text"] = text
    if "tools" in source:
        tools = _translate_tools(source["tools"])
        if tools is None:
            return None
        translated["tools"] = tools
        for index, _tool in enumerate(tools):
            for field_name in ("name", "description", "parameters", "strict"):
                paths[f"tools[{index}].{field_name}"] = f"tools[{index}].function.{field_name}"
        if tools:
            translated["include"] = ["reasoning.encrypted_content"]
    if "tool_choice" in source:
        choice = _translate_tool_choice(source["tool_choice"])
        if choice is None:
            return None
        translated["tool_choice"] = choice
    options = source.get("stream_options")
    if options is not None:
        if not isinstance(options, dict) or set(options) - {"include_usage", "include_obfuscation"}:
            return None
        if "include_obfuscation" in options:
            translated["stream_options"] = {"include_obfuscation": options["include_obfuscation"]}
    return ChatResponsesTranslation(body=translated, parameter_paths=paths)


def _is_neutral_chat_field(name: str, value: JSONValue) -> bool:
    if name in _NEUTRAL_ZERO_FIELDS:
        return value == 0 and not isinstance(value, bool)
    if name == "n":
        return value == 1 and not isinstance(value, bool)
    if name == "logprobs":
        return value is False
    if name == "logit_bias":
        return isinstance(value, dict) and not value
    if name == "modalities":
        return value == ["text"]
    return False


def _translate_response_format(value: JSONValue) -> JSONDict | None:
    if not isinstance(value, dict):
        return None
    format_type = value.get("type")
    if format_type in ("text", "json_object") and set(value) == {"type"}:
        return dict(value)
    if format_type != "json_schema" or set(value) != {"type", "json_schema"}:
        return None
    schema = value.get("json_schema")
    if not isinstance(schema, dict) or set(schema) - {"name", "description", "schema", "strict"}:
        return None
    translated: JSONDict = {"type": "json_schema", **schema}
    if "strict" not in translated:
        translated["strict"] = False
    return translated


def _translate_tools(value: JSONValue) -> list[JSONValue] | None:
    if not isinstance(value, list):
        return None
    tools: list[JSONValue] = []
    for tool in value:
        if not isinstance(tool, dict) or tool.get("type") != "function":
            return None
        if set(tool) != {"type", "function"}:
            return None
        definition = tool.get("function")
        if not isinstance(definition, dict):
            return None
        if set(definition) - {"name", "description", "parameters", "strict"}:
            return None
        translated: JSONDict = {"type": "function", **definition}
        if "strict" not in translated:
            translated["strict"] = False
        tools.append(translated)
    return tools


def _translate_tool_choice(value: JSONValue) -> JSONValue:
    if isinstance(value, str) and value in ("auto", "none", "required"):
        return value
    if not isinstance(value, dict) or value.get("type") != "function":
        return None
    definition = value.get("function")
    if set(value) != {"type", "function"} or not isinstance(definition, dict):
        return None
    if set(definition) != {"name"}:
        return None
    return {"type": "function", "name": definition["name"]}


def _translate_content(
    value: JSONValue,
    role: str,
    *,
    paths: dict[str, str],
    input_path: str,
    message_path: str,
) -> JSONValue:
    if isinstance(value, str) or value is None:
        return value
    if not isinstance(value, list):
        return None
    parts: list[JSONValue] = []
    for part_index, part in enumerate(value):
        if not isinstance(part, dict):
            return None
        if part.get("type") == "text" and set(part) == {"type", "text"}:
            parts.append(
                {
                    "type": "output_text" if role == "assistant" else "input_text",
                    "text": part["text"],
                }
            )
        elif (
            part.get("type") == "image_url"
            and role == "user"
            and set(part) == {"type", "image_url"}
        ):
            image = part["image_url"]
            if not isinstance(image, dict) or set(image) - {"url", "detail"} or "url" not in image:
                return None
            translated: JSONDict = {"type": "input_image", "image_url": image["url"]}
            if "detail" in image:
                translated["detail"] = image["detail"]
            paths[f"{input_path}[{part_index}].image_url"] = (
                f"{message_path}[{part_index}].image_url.url"
            )
            paths[f"{input_path}[{part_index}].detail"] = (
                f"{message_path}[{part_index}].image_url.detail"
            )
            parts.append(translated)
        else:
            return None
    return parts


def _translate_messages(
    value: JSONValue,
    provider_replays: Mapping[int, ProviderReplay],
    paths: dict[str, str],
    for_token_count: bool,
) -> list[JSONValue] | None:
    if not isinstance(value, list):
        return None
    if for_token_count and any(
        isinstance(message, dict) and source_has_reasoning(message) for message in value
    ):
        value = sanitize_openai_request_messages({"messages": value})["messages"]
        if not isinstance(value, list):
            return None
    items: list[JSONValue] = []
    for index, message in enumerate(value):
        replay = provider_replays.get(index)
        if isinstance(message, dict) and replay is not None and replay.matches_assistant(message):
            native_items = replay.native_items()
            for offset, _item in enumerate(native_items):
                paths[f"input[{len(items) + offset}]"] = f"messages[{index}]"
            items.extend(native_items)
            continue
        if not isinstance(message, dict):
            return None
        if for_token_count:
            reasoning = message.pop("reasoning_content", None)
            if isinstance(reasoning, str) and reasoning:
                paths[f"input[{len(items)}]"] = f"messages[{index}].reasoning_content"
                items.append(build_response_reasoning_item(len(items), text=reasoning))
        if set(message) - _MESSAGE_FIELDS:
            return None
        role = message.get("role")
        if role == "tool":
            if set(message) - {"role", "content", "tool_call_id"}:
                return None
            call_id = message.get("tool_call_id")
            output = message.get("content")
            if not isinstance(call_id, str) or not call_id or not isinstance(output, str):
                return None
            paths[f"input[{len(items)}]"] = f"messages[{index}]"
            paths[f"input[{len(items)}].call_id"] = f"messages[{index}].tool_call_id"
            paths[f"input[{len(items)}].output"] = f"messages[{index}].content"
            items.append({"type": "function_call_output", "call_id": call_id, "output": output})
            continue
        if role not in ("system", "developer", "user", "assistant") or not isinstance(role, str):
            return None
        if "tool_call_id" in message:
            return None
        content = _translate_content(
            message.get("content"),
            role,
            paths=paths,
            input_path=f"input[{len(items)}].content",
            message_path=f"messages[{index}].content",
        )
        if content is None and message.get("content") is not None:
            return None
        refusal = message.get("refusal")
        if refusal is not None:
            if role != "assistant" or not isinstance(refusal, str):
                return None
            parts: list[JSONValue] = []
            if isinstance(content, str) and content:
                parts.append({"type": "output_text", "text": content})
            elif isinstance(content, list):
                parts.extend(content)
            parts.append({"type": "refusal", "refusal": refusal})
            content = parts
        calls = message.get("tool_calls")
        if content is not None or not calls:
            paths[f"input[{len(items)}]"] = f"messages[{index}]"
            items.append(
                {"type": "message", "role": role, "content": content if content is not None else ""}
            )
        if calls is not None:
            if role != "assistant" or not isinstance(calls, list):
                return None
            for call_index, call in enumerate(calls):
                if not isinstance(call, dict) or call.get("type") != "function":
                    return None
                if set(call) != {"id", "type", "function"}:
                    return None
                function = call.get("function")
                if not isinstance(function, dict) or set(function) != {"name", "arguments"}:
                    return None
                call_id = call.get("id")
                if not isinstance(call_id, str) or not call_id:
                    return None
                origin = f"messages[{index}].tool_calls[{call_index}]"
                paths[f"input[{len(items)}]"] = origin
                paths[f"input[{len(items)}].call_id"] = f"{origin}.id"
                paths[f"input[{len(items)}].name"] = f"{origin}.function.name"
                paths[f"input[{len(items)}].arguments"] = f"{origin}.function.arguments"
                items.append({"type": "function_call", "call_id": call_id, **function})
    return items
