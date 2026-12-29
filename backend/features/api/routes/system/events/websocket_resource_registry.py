"""SoAI - WebSocket snapshot and live resource registrations [backend/features/api/routes/system/events/websocket_resource_registry.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.events.types_chat_libraries import (
    ChatPresetLibraryChangedEvent,
    MemoryLibraryChangedEvent,
    PeopleChatChangedEvent,
    PeopleDirectoryChangedEvent,
    StudioPresetLibraryChangedEvent,
)
from core.events.types_conversation import ChatStreamTokenRateEvent
from core.events.types_models_model_events import (
    ModelDiscoveryChangedEvent,
    ModelLastUsedChangedEvent,
)
from core.events.types_plugins import PluginLastUsedChangedEvent
from core.events.types_system import (
    ChatStreamActivityChangedEvent,
    ChatStreamEvent,
    ChatStreamStatusPreviewEvent,
    HardwareSnapshotUpdatedEvent,
    MetricsUpdatedEvent,
    PowerOperationChangedEvent,
    ProcessListUpdatedEvent,
    ToolCallLiveUpdatedEvent,
)
from core.state.access import AccessAction
from features.api.routes.system.events.agent_event_types import (
    REALTIME_AGENT_EVENT_TYPES,
)
from features.api.routes.system.events.people_chat import (
    PEOPLE_ACTIONS,
    PEOPLE_RESOURCE,
    snapshot_people,
)
from features.api.routes.system.events.snapshots.handlers_chat_libraries import (
    snapshot_chat_presets,
    snapshot_memory_library,
    snapshot_studio_presets,
)
from features.api.routes.system.events.snapshots.handlers_chat_tool_calls import (
    snapshot_webui_chat_tool_call_live_events_page,
    snapshot_webui_chat_tool_calls_by_call_id,
)
from features.api.routes.system.events.snapshots.handlers_collections import (
    snapshot_models_collection,
    snapshot_plugins_capabilities_manifest,
    snapshot_plugins_collection,
    snapshot_prompts_collection,
    snapshot_system_metrics,
    snapshot_tasks_cancellations,
)
from features.api.routes.system.events.snapshots.handlers_files import (
    snapshot_file_explorer_list,
)
from features.api.routes.system.events.snapshots.handlers_hardware import (
    snapshot_hardware_capabilities,
    snapshot_hardware_gpu_capabilities,
    snapshot_hardware_gpu_settings_update,
    snapshot_hardware_gpu_slot_apply,
    snapshot_hardware_gpu_slot_preview,
    snapshot_hardware_gpu_slot_store,
    snapshot_hardware_gpu_slots,
    snapshot_hardware_gpu_soaibench_history,
    snapshot_hardware_gpu_soaibench_runs,
    snapshot_hardware_gpu_soaibench_start,
    snapshot_hardware_gpu_soaibench_status,
    snapshot_hardware_gpu_soaibench_stop,
    snapshot_hardware_process_kill,
    snapshot_hardware_processes,
    snapshot_hardware_snapshot,
)
from features.api.routes.system.events.snapshots.handlers_hardware_history import (
    snapshot_hardware_export,
    snapshot_hardware_history,
)
from features.api.routes.system.events.snapshots.handlers_latest_usage import (
    snapshot_models_last_used,
    snapshot_plugins_last_used,
)
from features.api.routes.system.events.snapshots.handlers_metrics import (
    snapshot_metrics_capabilities,
    snapshot_metrics_export,
    snapshot_metrics_history,
)
from features.api.routes.system.events.snapshots.handlers_models import (
    snapshot_model_parameters,
    snapshot_models_discovery,
)
from features.api.routes.system.events.snapshots.handlers_openai_api_keys import (
    snapshot_openai_api_key_quota_status,
    snapshot_openai_api_key_usage,
)
from features.api.routes.system.events.snapshots.handlers_openai_models import (
    snapshot_openai_models,
)
from features.api.routes.system.events.snapshots.handlers_plugins import (
    snapshot_providers_collection,
)
from features.api.routes.system.events.snapshots.handlers_routing import (
    snapshot_routing_config,
    snapshot_routing_virtual_models,
)
from features.api.routes.system.events.snapshots.handlers_skills import (
    snapshot_conversation_skills,
    snapshot_skill_library,
)
from features.api.routes.system.events.snapshots.handlers_system import (
    snapshot_system_health,
    snapshot_system_info,
    snapshot_system_logs_core,
    snapshot_system_status,
)
from features.api.routes.system.events.snapshots.handlers_tasks import (
    snapshot_tasks_active,
    snapshot_tasks_by_id,
)
from features.api.routes.system.events.snapshots.handlers_wallpaper import (
    snapshot_wallpaper_status,
)
from features.api.routes.system.events.snapshots.handlers_webui import (
    snapshot_webui_chat_activity,
    snapshot_webui_chat_attention,
    snapshot_webui_model_setup,
    snapshot_webui_notifications,
    snapshot_webui_permissions,
)
from features.api.routes.system.events.snapshots.handlers_webui_chat_agent import (
    snapshot_webui_chat_agent_checkpoint,
    snapshot_webui_chat_agent_plan,
    snapshot_webui_chat_agent_todo,
)
from features.api.routes.system.events.websocket_permission_rules import (
    STUDIO_WEBSOCKET_READ_ACTIONS,
)

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from fastapi import WebSocket

    from core.events.types_base import Event
    from core.types.json import JSONDict, JSONValue
    from features.api.streaming.websocket import WebsocketConnection

    type SnapshotHandler = Callable[
        [JSONDict, WebsocketConnection, WebSocket],
        Awaitable[JSONValue],
    ]
    type WebsocketResource = tuple[
        AccessAction | frozenset[AccessAction], SnapshotHandler | None, tuple[type[Event], ...]
    ]

__all__ = (
    "RESOURCE_POWER_OPERATIONS",
    "RESOURCE_STUDIO_PRESETS",
    "RESOURCE_WEBUI_CHAT_PRESENTATION",
    "WEBSOCKET_RESOURCES",
    "is_websocket_chat_presentation_event_type",
    "resolve_websocket_resource",
    "websocket_resource_interest_event_types",
)

RESOURCE_POWER_OPERATIONS = "system.power.operations"
RESOURCE_STUDIO_PRESETS = "studio.presets"
RESOURCE_WEBUI_CHAT_PRESENTATION = "webui.chat.presentation"

_CHAT_PRESENTATION_EVENTS: tuple[type[Event], ...] = (
    ChatStreamEvent,
    ChatStreamStatusPreviewEvent,
    ChatStreamTokenRateEvent,
    ToolCallLiveUpdatedEvent,
    *REALTIME_AGENT_EVENT_TYPES,
)
WEBSOCKET_RESOURCES: tuple[tuple[str, WebsocketResource], ...] = (
    (
        PEOPLE_RESOURCE,
        (PEOPLE_ACTIONS, snapshot_people, (PeopleChatChangedEvent, PeopleDirectoryChangedEvent)),
    ),
    (
        "memory.library",
        (AccessAction.AUTH_COOKIE, snapshot_memory_library, (MemoryLibraryChangedEvent,)),
    ),
    (
        "chat.presets",
        (AccessAction.AUTH_COOKIE, snapshot_chat_presets, (ChatPresetLibraryChangedEvent,)),
    ),
    (
        RESOURCE_STUDIO_PRESETS,
        (
            STUDIO_WEBSOCKET_READ_ACTIONS,
            snapshot_studio_presets,
            (StudioPresetLibraryChangedEvent,),
        ),
    ),
    ("prompts.collection", (AccessAction.AUTH_COOKIE, snapshot_prompts_collection, ())),
    ("skills.library", (AccessAction.AUTH_COOKIE, snapshot_skill_library, ())),
    ("skills.selection", (AccessAction.AUTH_COOKIE, snapshot_conversation_skills, ())),
    ("models.collection", (AccessAction.MODEL_READ, snapshot_models_collection, ())),
    (
        "models.last_used",
        (AccessAction.MODEL_READ, snapshot_models_last_used, (ModelLastUsedChangedEvent,)),
    ),
    (
        "models.discovery",
        (AccessAction.MODEL_READ, snapshot_models_discovery, (ModelDiscoveryChangedEvent,)),
    ),
    ("models.parameters", (AccessAction.MODEL_READ, snapshot_model_parameters, ())),
    ("routing.config", (AccessAction.MODEL_ROUTING_READ, snapshot_routing_config, ())),
    (
        "routing.virtualModels",
        (AccessAction.MODEL_ROUTING_READ, snapshot_routing_virtual_models, ()),
    ),
    ("plugins.collection", (AccessAction.PLUGIN_READ, snapshot_plugins_collection, ())),
    (
        "plugins.last_used",
        (AccessAction.PLUGIN_READ, snapshot_plugins_last_used, (PluginLastUsedChangedEvent,)),
    ),
    (
        "plugins.capabilities.manifest",
        (AccessAction.PLUGIN_READ, snapshot_plugins_capabilities_manifest, ()),
    ),
    ("providers.collection", (AccessAction.PLUGIN_READ, snapshot_providers_collection, ())),
    (
        "hardware.snapshot",
        (AccessAction.HARDWARE_READ, snapshot_hardware_snapshot, (HardwareSnapshotUpdatedEvent,)),
    ),
    ("hardware.capabilities", (AccessAction.HARDWARE_READ, snapshot_hardware_capabilities, ())),
    (
        "hardware.gpu.capabilities",
        (AccessAction.HARDWARE_READ, snapshot_hardware_gpu_capabilities, ()),
    ),
    (
        "hardware.gpu.soaibench.start",
        (AccessAction.HW_GPU_TUNING, snapshot_hardware_gpu_soaibench_start, ()),
    ),
    (
        "hardware.gpu.soaibench.status",
        (AccessAction.HARDWARE_READ, snapshot_hardware_gpu_soaibench_status, ()),
    ),
    (
        "hardware.gpu.soaibench.stop",
        (AccessAction.RECOVERY_ADMIN, snapshot_hardware_gpu_soaibench_stop, ()),
    ),
    (
        "hardware.gpu.soaibench.history",
        (AccessAction.HARDWARE_READ, snapshot_hardware_gpu_soaibench_history, ()),
    ),
    (
        "hardware.gpu.soaibench.runs",
        (AccessAction.HARDWARE_READ, snapshot_hardware_gpu_soaibench_runs, ()),
    ),
    (
        "hardware.gpu.settings.update",
        (AccessAction.HW_GPU_TUNING, snapshot_hardware_gpu_settings_update, ()),
    ),
    ("hardware.gpu.slots", (AccessAction.HARDWARE_READ, snapshot_hardware_gpu_slots, ())),
    (
        "hardware.gpu.slots.preview",
        (AccessAction.HW_GPU_TUNING, snapshot_hardware_gpu_slot_preview, ()),
    ),
    (
        "hardware.gpu.slots.apply",
        (AccessAction.HW_GPU_TUNING, snapshot_hardware_gpu_slot_apply, ()),
    ),
    (
        "hardware.gpu.slots.store",
        (AccessAction.HW_GPU_TUNING, snapshot_hardware_gpu_slot_store, ()),
    ),
    (
        "hardware.processes",
        (AccessAction.HW_PROCESS_VIEW, snapshot_hardware_processes, (ProcessListUpdatedEvent,)),
    ),
    ("hardware.process.kill", (AccessAction.RECOVERY_ADMIN, snapshot_hardware_process_kill, ())),
    ("tasks.active", (AccessAction.AUTH_COOKIE, snapshot_tasks_active, ())),
    ("tasks.by_id", (AccessAction.AUTH_COOKIE, snapshot_tasks_by_id, ())),
    (
        "tasks.cancellations",
        (AccessAction.REQUEST_CANCELLATION_ADMIN, snapshot_tasks_cancellations, ()),
    ),
    ("hardware.history", (AccessAction.HARDWARE_READ, snapshot_hardware_history, ())),
    ("hardware.export", (AccessAction.HARDWARE_READ, snapshot_hardware_export, ())),
    ("system.info", (AccessAction.SYSTEM_STATUS_READ, snapshot_system_info, ())),
    ("system.health", (AccessAction.SYSTEM_STATUS_READ, snapshot_system_health, ())),
    ("system.status", (AccessAction.SYSTEM_STATUS_READ, snapshot_system_status, ())),
    ("system.logs.core", (AccessAction.LOG_ACCESS, snapshot_system_logs_core, ())),
    ("system.metrics", (AccessAction.AUTH_COOKIE, snapshot_system_metrics, (MetricsUpdatedEvent,))),
    ("system.metrics.capabilities", (AccessAction.AUTH_COOKIE, snapshot_metrics_capabilities, ())),
    ("system.metrics.history", (AccessAction.AUTH_COOKIE, snapshot_metrics_history, ())),
    ("system.metrics.export", (AccessAction.AUTH_COOKIE, snapshot_metrics_export, ())),
    ("file_explorer.list", (AccessAction.FILE_EXPLORER_READ, snapshot_file_explorer_list, ())),
    (
        "openai_api_keys.quota.status",
        (AccessAction.OPENAI_API_ADMIN, snapshot_openai_api_key_quota_status, ()),
    ),
    ("openai_api_keys.usage", (AccessAction.OPENAI_API_ADMIN, snapshot_openai_api_key_usage, ())),
    ("openai.models", (AccessAction.OPENAI_API, snapshot_openai_models, ())),
    ("webui.wallpaper.status", (AccessAction.AUTH_COOKIE, snapshot_wallpaper_status, ())),
    ("webui.model_setup", (AccessAction.AUTH_COOKIE, snapshot_webui_model_setup, ())),
    ("webui.permissions", (AccessAction.AUTH_COOKIE, snapshot_webui_permissions, ())),
    ("webui.notifications", (AccessAction.NOTIFICATIONS, snapshot_webui_notifications, ())),
    ("webui.chat.attention", (AccessAction.AUTH_COOKIE, snapshot_webui_chat_attention, ())),
    (
        "webui.chat.activity",
        (AccessAction.AUTH_COOKIE, snapshot_webui_chat_activity, (ChatStreamActivityChangedEvent,)),
    ),
    (
        "webui.chat.tool_calls.by_call_id",
        (AccessAction.AUTH_COOKIE, snapshot_webui_chat_tool_calls_by_call_id, ()),
    ),
    (
        "webui.chat.tool_call_live_events.page",
        (AccessAction.AUTH_COOKIE, snapshot_webui_chat_tool_call_live_events_page, ()),
    ),
    (
        "webui.chat.agent.checkpoint",
        (AccessAction.AUTH_COOKIE, snapshot_webui_chat_agent_checkpoint, ()),
    ),
    ("webui.chat.agent.todo", (AccessAction.AUTH_COOKIE, snapshot_webui_chat_agent_todo, ())),
    ("webui.chat.agent.plan", (AccessAction.AUTH_COOKIE, snapshot_webui_chat_agent_plan, ())),
    (RESOURCE_POWER_OPERATIONS, (AccessAction.SYSTEM_POWER, None, (PowerOperationChangedEvent,))),
    (RESOURCE_WEBUI_CHAT_PRESENTATION, (AccessAction.AUTH_COOKIE, None, _CHAT_PRESENTATION_EVENTS)),
)


def resolve_websocket_resource(resource: str) -> WebsocketResource | None:
    for registered_resource, registration in WEBSOCKET_RESOURCES:
        if registered_resource == resource:
            return registration
    return None


def websocket_resource_interest_event_types() -> set[type[Event]]:
    return {
        event_type for _, (_, _, event_types) in WEBSOCKET_RESOURCES for event_type in event_types
    }


def is_websocket_chat_presentation_event_type(event_type: type[Event]) -> bool:
    return event_type in _CHAT_PRESENTATION_EVENTS
