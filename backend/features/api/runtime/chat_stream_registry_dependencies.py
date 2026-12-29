"""SoAI - Chat stream registry dependencies [backend/features/api/runtime/chat_stream_registry_dependencies.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass

from core.di.validation import require_dependencies
from core.events.protocols import EventBusProtocol

__all__ = ("ChatStreamRegistryDependencies",)


@dataclass(frozen=True, slots=True)
class ChatStreamRegistryDependencies:
    event_bus: EventBusProtocol

    def __post_init__(self) -> None:
        require_dependencies(owner="ChatStreamRegistryDependencies", event_bus=self.event_bus)
