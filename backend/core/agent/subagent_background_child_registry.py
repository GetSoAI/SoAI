"""SoAI - Running subagent background-child sink registry [backend/core/agent/subagent_background_child_registry.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, override

from core.agent.protocols import SubagentBackgroundChildRegistryProtocol
from core.di.validation import require_dependencies
from core.errors.exceptions import StateError

if TYPE_CHECKING:
    from core.agent.protocols import SubagentBackgroundChildSinkProtocol
    from core.agent.subagent_child_tool_calls import SubagentParentToolCallKey

__all__ = ("SubagentBackgroundChildRegistry", "SubagentBackgroundChildRegistryDependencies")


@dataclass(frozen=True, slots=True)
class SubagentBackgroundChildRegistryDependencies:
    sinks: dict[SubagentParentToolCallKey, SubagentBackgroundChildSinkProtocol]

    def __post_init__(self) -> None:
        require_dependencies(owner="SubagentBackgroundChildRegistryDependencies", sinks=self.sinks)


class SubagentBackgroundChildRegistry(SubagentBackgroundChildRegistryProtocol):

    def __init__(self, deps: SubagentBackgroundChildRegistryDependencies) -> None:
        self._sinks = deps.sinks

    @override
    def register(
        self,
        key: SubagentParentToolCallKey,
        sink: SubagentBackgroundChildSinkProtocol,
    ) -> None:
        existing = self._sinks.get(key)
        if existing is not None and existing is not sink:
            raise StateError("A subagent parent tool call already has a running writer.")
        self._sinks[key] = sink

    @override
    def unregister(
        self,
        key: SubagentParentToolCallKey,
        sink: SubagentBackgroundChildSinkProtocol,
    ) -> None:
        if self._sinks.get(key) is sink:
            del self._sinks[key]

    @override
    def resolve(
        self,
        key: SubagentParentToolCallKey,
    ) -> SubagentBackgroundChildSinkProtocol | None:
        return self._sinks.get(key)
