"""SoAI - Private identity-bound native provider replay [backend/core/openai/provider_replay.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from core.errors.exceptions import ValidationError
from core.models.model_context import ModelContext
from core.models.provider_backing import get_model_provider_id
from core.openai.stream_transcript.payload_segments import extract_reasoning_text_from_source
from core.openai.tool_call_arguments import normalize_openai_tool_call_arguments
from core.serialization.json import serialize_json_compact_stable
from core.serialization.json_parsing import parse_json_value
from core.types.json import JSONDict, JSONValue
from core.types.json_value import copy_json_dict, require_json_dict_list
from core.validation.integers import is_non_negative_strict_int
from core.validation.strings import coerce_required_non_empty_str

__all__ = (
    "PROVIDER_REPLAY_FIELD",
    "read_provider_replay",
    "ProviderReplay",
    "extract_provider_replays",
    "project_public_inference_payload",
    "restore_provider_replays",
)

PROVIDER_REPLAY_FIELD = "_soai_provider_replay"
_REPLAY_FIELDS = frozenset(
    {
        "plugin",
        "universal_id",
        "source_model_id",
        "provider_id",
        "provider_revision",
        "native_items",
        "batch_fingerprint",
    }
)


@dataclass(frozen=True, slots=True)
class ProviderReplay:
    plugin: str
    universal_id: str
    source_model_id: str
    provider_id: str | None
    provider_revision: int | None
    native_items_json: str
    batch_fingerprint: str

    @classmethod
    def capture(
        cls, *, model_context: ModelContext, assistant: JSONDict, native_items: Sequence[JSONValue]
    ) -> ProviderReplay | None:
        fingerprint = _assistant_fingerprint(assistant)
        if fingerprint is None:
            return None
        items = require_json_dict_list(native_items, label="Native provider replay items")
        revision = (model_context.provider_details or {}).get("revision")
        return cls(
            plugin=model_context.plugin,
            universal_id=model_context.universal_id,
            source_model_id=model_context.source_model_id,
            provider_id=get_model_provider_id(model_context.provider_details or {}),
            provider_revision=revision if is_non_negative_strict_int(revision) else None,
            native_items_json=serialize_json_compact_stable(items),
            batch_fingerprint=fingerprint,
        )

    @classmethod
    def from_payload(cls, value: JSONValue) -> ProviderReplay:
        if not isinstance(value, dict) or set(value) != _REPLAY_FIELDS:
            raise ValidationError("Private provider replay metadata is malformed.")
        provider_id, revision, fingerprint = (
            value.get("provider_id"),
            value.get("provider_revision"),
            value.get("batch_fingerprint"),
        )
        if provider_id is not None and (not isinstance(provider_id, str) or not provider_id):
            raise ValidationError("Private provider replay identity is malformed.")
        if revision is not None and not is_non_negative_strict_int(revision):
            raise ValidationError("Private provider replay revision is malformed.")
        if (
            not isinstance(fingerprint, str)
            or len(fingerprint) != 64
            or any(character not in "0123456789abcdef" for character in fingerprint)
        ):
            raise ValidationError("Private provider replay fingerprint is malformed.")
        items = require_json_dict_list(
            value.get("native_items"), label="Native provider replay items"
        )
        return cls(
            plugin=coerce_required_non_empty_str(value.get("plugin"), label="Replay plugin"),
            universal_id=coerce_required_non_empty_str(
                value.get("universal_id"), label="Replay model identity"
            ),
            source_model_id=coerce_required_non_empty_str(
                value.get("source_model_id"), label="Replay source model"
            ),
            provider_id=provider_id,
            provider_revision=revision,
            native_items_json=serialize_json_compact_stable(items),
            batch_fingerprint=fingerprint,
        )

    def native_items(self) -> list[JSONDict]:
        return require_json_dict_list(
            parse_json_value(self.native_items_json, field="Native provider replay"),
            label="Native provider replay items",
        )

    def to_payload(self) -> JSONDict:
        return {
            "plugin": self.plugin,
            "universal_id": self.universal_id,
            "source_model_id": self.source_model_id,
            "provider_id": self.provider_id,
            "provider_revision": self.provider_revision,
            "native_items": self.native_items(),
            "batch_fingerprint": self.batch_fingerprint,
        }

    def matches_assistant(self, assistant: JSONDict) -> bool:
        return self.batch_fingerprint == _assistant_fingerprint(assistant)

    def matches(self, model_context: ModelContext, assistant: JSONDict) -> bool:
        revision = (model_context.provider_details or {}).get("revision")
        return (
            self.plugin == model_context.plugin
            and self.universal_id == model_context.universal_id
            and self.source_model_id == model_context.source_model_id
            and self.provider_id == get_model_provider_id(model_context.provider_details or {})
            and self.provider_revision
            == (revision if is_non_negative_strict_int(revision) else None)
            and self.matches_assistant(assistant)
        )


def _assistant_fingerprint(assistant: JSONDict) -> str | None:
    if assistant.get("role") != "assistant":
        return None
    content = assistant.get("content")
    if content is not None and not isinstance(content, str):
        return None
    calls = assistant.get("tool_calls", [])
    if not isinstance(calls, list):
        return None
    canonical_calls: list[JSONValue] = []
    for call in calls:
        if not isinstance(call, dict) or call.get("type") != "function":
            return None
        definition = call.get("function")
        if not isinstance(definition, dict):
            return None
        arguments, serialized_arguments, error = normalize_openai_tool_call_arguments(
            definition.get("arguments"),
            tool_name=str(definition.get("name") or "").strip(),
            sort_keys=True,
        )
        if error is not None or arguments is None:
            return None
        canonical_calls.append(
            {
                "id": call.get("id"),
                "type": "function",
                "function": {"name": definition.get("name"), "arguments": serialized_arguments},
            }
        )
    canonical: JSONDict = {
        "role": "assistant",
        "content": content.strip() if isinstance(content, str) else "",
        "reasoning_content": extract_reasoning_text_from_source(assistant),
        "tool_calls": canonical_calls,
    }
    if assistant.get("refusal") is not None:
        canonical["refusal"] = assistant["refusal"]
    for field_name in ("name", "audio", "function_call", "tool_call_id"):
        if field_name in assistant:
            canonical[field_name] = assistant[field_name]
    return hashlib.sha256(serialize_json_compact_stable(canonical).encode("utf-8")).hexdigest()


def extract_provider_replays(payload: JSONDict) -> tuple[JSONDict, dict[int, ProviderReplay]]:
    clean = copy_json_dict(payload)
    messages = clean.get("messages")
    records: dict[int, ProviderReplay] = {}
    if isinstance(messages, list):
        for index, message in enumerate(messages):
            if isinstance(message, dict) and PROVIDER_REPLAY_FIELD in message:
                records[index] = ProviderReplay.from_payload(message.pop(PROVIDER_REPLAY_FIELD))
    return (clean, records)


def restore_provider_replays(payload: JSONDict, records: Mapping[int, ProviderReplay]) -> JSONDict:
    restored = copy_json_dict(payload)
    messages = restored.get("messages")
    if isinstance(messages, list):
        for index, replay in records.items():
            if index >= len(messages):
                continue
            message = messages[index]
            if isinstance(message, dict) and replay.matches_assistant(message):
                message[PROVIDER_REPLAY_FIELD] = replay.to_payload()
    return restored


def project_public_inference_payload(payload: JSONDict) -> JSONDict:
    return {
        name: _project_public_value(value)
        for name, value in payload.items()
        if name != PROVIDER_REPLAY_FIELD
    }


def _project_public_value(value: JSONValue) -> JSONValue:
    if isinstance(value, Mapping):
        return project_public_inference_payload(dict(value))
    if isinstance(value, list | tuple):
        return [_project_public_value(item) for item in value]
    return value


def read_provider_replay(payload: Mapping[str, JSONValue] | None) -> ProviderReplay | None:
    if payload is None or PROVIDER_REPLAY_FIELD not in payload:
        return None
    return ProviderReplay.from_payload(payload[PROVIDER_REPLAY_FIELD])
