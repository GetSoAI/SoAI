"""SoAI - Native agent tool schema disclosure [backend/features/agent/runtime/tool_schema_disclosure.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.agent.tool_call_fields import resolve_tool_call_name
from core.errors.exceptions import ValidationError
from core.mcp.browser_tool_names import BROWSER_RESEARCH_TOOLS
from core.mcp.default_tool_names import DEFAULT_WEB_SEARCH_TOOL, WEB_SEARCH_MCP_TOOLS
from core.mcp.qualified_name import decode_qualified_tool_name
from core.mcp.tool_request_signals import request_instruction_text
from core.mcp.tool_schema_search import (
    DIRECT_TOOL_SCHEMA_LIMIT,
    MAX_NATIVE_TOOL_SCHEMAS,
    TOOL_SCHEMA_DIRECT_FIELD,
    TOOL_SCHEMA_SEARCH_DESCRIPTION,
    TOOL_SCHEMA_SEARCH_NAME,
    TOOL_SCHEMA_SEARCH_PERMITTED_FIELD,
    build_tool_schema_reference_pattern,
    build_tool_schema_search_parameters,
    find_request_tool_schema_names,
)
from core.openai.content_text_coercion import coerce_openai_content_text
from core.openai.internal_retry_prompt import is_internal_retry_message
from core.serialization.json import serialize_json_compact_stable_strict
from core.serialization.json_parsing import parse_json_dict
from core.types.json_value import coerce_json_dict, copy_json_dict
from core.validation.integers import is_strict_int
from features.agent.runtime.context_compaction.history import is_user_history_message
from features.agent.runtime.context_compaction.summary import extract_summary_text_from_message
from features.agent.runtime.request_messages import project_provider_messages
from features.agent.runtime.tool_context_profiles import collect_profiles_from_tool_payloads

if TYPE_CHECKING:
    from core.types.json import JSONDict

__all__ = ("project_tool_schemas", "prepare_provider_request")


def prepare_provider_request(request_payload: JSONDict) -> JSONDict:
    projected = project_tool_schemas(request_payload)
    messages = projected.get("messages")
    if isinstance(messages, list):
        canonical_messages: list[JSONDict] = []
        for message in messages:
            if not isinstance(message, dict):
                raise ValidationError("Agent prompt messages must be objects.")
            canonical_messages.append(message)
        projected["messages"] = project_provider_messages(canonical_messages)
    return projected


def _read_tool_metadata(messages: list[JSONDict]) -> JSONDict | None:
    for message in messages:
        content = message.get("content")
        if (
            message.get("role") == "system"
            and isinstance(content, str)
            and content.startswith("<agent_tool_context>")
            and content.endswith("</agent_tool_context>")
        ):
            try:
                return parse_json_dict(
                    content[len("<agent_tool_context>") : -len("</agent_tool_context>")],
                    field="agent tool metadata",
                )
            except ValidationError:
                return None
    return None


def _initial_schema_names(definitions: dict[str, JSONDict], entries: list[JSONDict]) -> set[str]:
    selected = {
        "read_file",
        "list_dir",
        "apply_patch",
        "write_file",
        "calculator",
        "datetime_current",
        "memory_recall",
        "memory_store",
        TOOL_SCHEMA_SEARCH_NAME,
    } & definitions.keys()
    profiles_by_name: dict[str, set[str]] = {}
    for entry in entries:
        name = entry.get("name")
        if not isinstance(name, str) or name not in definitions:
            continue
        if entry.get(TOOL_SCHEMA_DIRECT_FIELD) is True or (
            entry.get("category") == "shell" and decode_qualified_tool_name(name)[0] is None
        ):
            selected.add(name)
        profiles_by_name[name] = {
            profile
            for profile, enabled in collect_profiles_from_tool_payloads([entry]).items()
            if enabled
        }
    preferred = ["web_fetch", *BROWSER_RESEARCH_TOOLS, "glob_files", "grep_files"]
    providers = [name for name in definitions if name in WEB_SEARCH_MCP_TOOLS]
    if providers and selected.isdisjoint(providers):
        preferred.insert(
            0, DEFAULT_WEB_SEARCH_TOOL if DEFAULT_WEB_SEARCH_TOOL in providers else providers[0]
        )
    candidates = [name for name in preferred if name in definitions and name not in selected]
    while True:
        covered = selected.union(candidates)
        _cover_profiles(covered, profiles_by_name, definitions)
        if len(covered) <= MAX_NATIVE_TOOL_SCHEMAS + 1 or not candidates:
            return covered
        candidates.pop()


def _cover_profiles(
    selected: set[str], profiles_by_name: dict[str, set[str]], definitions: dict[str, JSONDict]
) -> None:
    uncovered: set[str] = set()
    for profiles in profiles_by_name.values():
        uncovered.update(profiles)
    for name in selected:
        uncovered.difference_update(profiles_by_name.get(name, set()))
    for name in sorted(
        (name for name in definitions if profiles_by_name.get(name, set()) & uncovered),
        key=lambda name: (len(serialize_json_compact_stable_strict(definitions[name])), name),
    ):
        profiles = profiles_by_name.get(name, set())
        if profiles & uncovered:
            selected.add(name)
            uncovered.difference_update(profiles)


def _current_request(messages: list[JSONDict]) -> tuple[int, str, list[str]]:
    for index in range(len(messages) - 1, -1, -1):
        message = messages[index]
        if not is_user_history_message(message):
            continue
        content = message.get("content")
        parts = content if isinstance(content, list) else [content]
        evidence = [
            request_instruction_text(coerce_openai_content_text(part))
            for part in parts
            if not isinstance(part, dict) or part.get("type") in (None, "text", "input_text")
        ]
        instructions = "\n".join(text for text, _ in evidence)
        if not is_internal_retry_message({"role": "user", "content": instructions}):
            return index, instructions, [reader for _, readers in evidence for reader in readers]
    return -1, "", []


def project_tool_schemas(request_payload: JSONDict) -> JSONDict:
    permitted = request_payload.get(TOOL_SCHEMA_SEARCH_PERMITTED_FIELD)
    request_payload = dict(request_payload)
    request_payload.pop(TOOL_SCHEMA_SEARCH_PERMITTED_FIELD, None)
    if request_payload.get("tool_choice") not in (None, "auto"):
        return request_payload
    if permitted is not True and permitted is not False:
        return request_payload
    tools_value = request_payload.get("tools")
    messages_value = request_payload.get("messages")
    if not isinstance(tools_value, list) or not isinstance(messages_value, list):
        return request_payload
    definitions: dict[str, JSONDict] = {}
    for value in tools_value:
        definition = coerce_json_dict(value)
        function = coerce_json_dict(definition.get("function")) if definition is not None else None
        name = function.get("name") if function is not None else None
        if (
            definition is None
            or definition.get("type") != "function"
            or not isinstance(name, str)
            or name in definitions
        ):
            return request_payload
        definitions[name] = definition
    if TOOL_SCHEMA_SEARCH_NAME not in definitions:
        return request_payload
    search_function = coerce_json_dict(definitions[TOOL_SCHEMA_SEARCH_NAME].get("function"))
    if (
        search_function is None
        or search_function.get("description") != TOOL_SCHEMA_SEARCH_DESCRIPTION
        or serialize_json_compact_stable_strict(search_function.get("parameters"))
        != serialize_json_compact_stable_strict(build_tool_schema_search_parameters())
    ):
        return request_payload
    if permitted is False:
        request_payload["tools"] = [
            definition
            for name, definition in definitions.items()
            if name != TOOL_SCHEMA_SEARCH_NAME
        ]
        return request_payload
    if len(definitions) <= DIRECT_TOOL_SCHEMA_LIMIT + 1:
        return request_payload
    messages: list[JSONDict] = []
    for value in messages_value:
        message = coerce_json_dict(value)
        if message is None:
            return request_payload
        messages.append(message)
    metadata = _read_tool_metadata(messages)
    if (
        metadata is None
        or not is_strict_int(metadata.get("version"))
        or metadata.get("version") != 1
        or metadata.get("agent_mode") not in ("chat", "plan", "execute")
        or not isinstance(metadata.get("profiles"), dict)
    ):
        return request_payload
    entries_value = metadata.get("tools")
    if not isinstance(entries_value, list):
        return request_payload
    entries: list[JSONDict] = []
    metadata_names: set[str] = set()
    for value in entries_value:
        entry = coerce_json_dict(value)
        name = entry.get("name") if entry is not None else None
        if entry is None or not isinstance(name, str):
            return request_payload
        entries.append(entry)
        metadata_names.add(name)
    if len(entries) != len(definitions) or metadata_names != definitions.keys():
        return request_payload
    core = _initial_schema_names(definitions, entries)
    latest_user, request_text, reader_references = _current_request(messages)
    reference_pattern = build_tool_schema_reference_pattern(definitions)
    history: list[str] = []
    for message in messages:
        if message.get("role") == "system":
            summary = extract_summary_text_from_message(message)
            if summary is not None:
                history.extend(reference_pattern.findall(summary))
    for message in messages:
        calls = message.get("tool_calls")
        if message.get("role") != "assistant" or not isinstance(calls, list):
            continue
        for value in calls:
            call = coerce_json_dict(value)
            if call is None:
                continue
            name = resolve_tool_call_name(call)
            if name in definitions:
                history.append(name)
    discovery_references: list[str] = []
    search_call_ids: set[str] = set()
    for message in messages[latest_user + 1 :]:
        if message.get("role") == "assistant":
            search_call_ids.clear()
            calls = message.get("tool_calls")
            if isinstance(calls, list):
                for value in calls:
                    call = coerce_json_dict(value)
                    if call is None:
                        continue
                    call_id = call.get("id")
                    if resolve_tool_call_name(call) == TOOL_SCHEMA_SEARCH_NAME and isinstance(
                        call_id, str
                    ):
                        search_call_ids.add(call_id)
            continue
        content = coerce_openai_content_text(message.get("content"))
        if message.get("role") != "tool" or not content:
            continue
        call_id = message.get("tool_call_id")
        if isinstance(call_id, str) and call_id in search_call_ids:
            try:
                result = parse_json_dict(content, field="tool schema search result")
            except ValidationError:
                continue
            loaded_names = result.get("loaded_tools")
            if isinstance(loaded_names, list):
                discovery_references.extend(
                    name for name in loaded_names if isinstance(name, str) and name in definitions
                )
        else:
            history.extend(reference_pattern.findall(content))
    priority = list(reversed(discovery_references))
    if request_text or reader_references:
        references = "\n".join([request_text, *reader_references])
        priority.extend(reversed(reference_pattern.findall(references)))
    if request_text:
        priority.extend(find_request_tool_schema_names(request_text, definitions))
    priority.extend(reversed(history))
    ordered = [name for name in definitions if name in core]
    for name in dict.fromkeys(priority):
        if len(ordered) >= MAX_NATIVE_TOOL_SCHEMAS + 1:
            break
        if name not in core:
            ordered.append(name)
    projected = dict(request_payload)
    projected["tools"] = [definitions[name] for name in ordered]
    return copy_json_dict(projected)
