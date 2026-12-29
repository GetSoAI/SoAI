"""SoAI - Request deduplication hash calculation [backend/orchestrator/queueing/deduplication_hash.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import hashlib

from core.errors.exceptions import StateError
from core.events.types_models_requests import TextToSpeechRequestReceived
from core.media.built_in_speech_catalog import find_built_in_speech_model
from core.openai.provider_replay import PROVIDER_REPLAY_FIELD
from core.orchestrator.routing_config import RoutingConfig
from core.serialization.json import (
    serialize_json_compact_stable,
    serialize_json_compact_stable_safe_default,
)
from core.tasks.orchestration_context import OrchestrationContext

__all__ = ("calculate_dedup_hash",)


def calculate_dedup_hash(
    context: OrchestrationContext,
    *,
    routing_config: RoutingConfig,
) -> str:
    event = context.event
    if event is None:
        raise StateError("Missing inference event for task dedup hash")
    hasher = hashlib.sha256()
    hasher.update(context.priority_assignment.priority.value.encode("utf-8"))
    hasher.update(
        serialize_json_compact_stable_safe_default(
            list(context.execution_universal_ids),
        ).encode("utf-8"),
    )
    if context.parameter_snapshot:
        hasher.update(serialize_json_compact_stable(context.parameter_snapshot).encode("utf-8"))
    payload = event.payload
    deduplication_keys = (
        tuple(routing_config.deduplication_keys) if routing_config.deduplication_keys else ()
    )
    is_built_in_speech = isinstance(event, TextToSpeechRequestReceived) and any(
        find_built_in_speech_model(identity) is not None
        for identity in context.execution_universal_ids
    )
    if is_built_in_speech:
        hasher.update(str(event.context.user_id).encode("utf-8"))
    if (
        is_built_in_speech
        or any(key == "payload_hash" for key in deduplication_keys)
        or not deduplication_keys
    ):
        payload_items = sorted(
            (payload_key, payload_value)
            for payload_key, payload_value in payload.items()
            if payload_key != "stream"
        )
    else:
        selected_keys = {key.strip() for key in deduplication_keys if key.strip()}
        if isinstance(event, TextToSpeechRequestReceived):
            selected_keys.add("response_format")
        payload_items = [
            (key, payload[key])
            for key in sorted(selected_keys)
            if key != "stream" and key in payload
        ]
    messages = payload.get("messages")
    if isinstance(messages, list):
        replay_identities = [
            (index, message[PROVIDER_REPLAY_FIELD])
            for index, message in enumerate(messages)
            if isinstance(message, dict) and PROVIDER_REPLAY_FIELD in message
        ]
        if replay_identities:
            hasher.update(serialize_json_compact_stable(replay_identities).encode("utf-8"))
    hasher.update(serialize_json_compact_stable(payload_items).encode("utf-8"))
    return hasher.hexdigest()
