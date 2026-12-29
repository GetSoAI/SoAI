"""SoAI - Task serialization protocol surfaces [backend/core/tasks/protocols_serialization.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import Protocol

from core.media.image_execution_binding import ImageExecutionBinding
from core.openai.stream_transcript.retention_budget import OpenAIStreamRetentionLimits
from core.orchestrator.request_priority import RequestPriorityAssignment
from core.studio.image_execution import ImageExecutionRecord
from core.tasks.enums import TaskStatus
from core.tasks.type_catalog import TaskTypeId
from core.translation.checkpoint import TranslationCheckpoint
from core.types.dict import FrozenJsonDict
from core.types.json import JSONValue

__all__ = (
    "ImageParameterSnapshotSurfaceProtocol",
    "OrchestrationContextPersistenceViewProtocol",
    "OrchestrationContextSerializationSurfaceProtocol",
    "TaskSerializationSurfaceProtocol",
    "TaskTerminalFieldsProtocol",
)


class ImageParameterSnapshotSurfaceProtocol(Protocol):
    @property
    def parameter_snapshot(self) -> tuple[dict[str, JSONValue], int] | None: ...

    @property
    def execution_universal_ids(self) -> tuple[str, ...]: ...

    @property
    def startup_params(self) -> dict[str, JSONValue]: ...

    @property
    def inference_params(self) -> dict[str, JSONValue]: ...

    @property
    def image_binding(self) -> ImageExecutionBinding | None: ...

    @property
    def image_execution(self) -> ImageExecutionRecord | None: ...

    @property
    def parameter_version(self) -> int | None: ...

    @property
    def startup_param_fingerprint(self) -> str | None: ...


class OrchestrationContextSerializationSurfaceProtocol(
    ImageParameterSnapshotSurfaceProtocol, Protocol
):
    @property
    def request_payload(self) -> dict[str, JSONValue]: ...

    @property
    def translation_checkpoint(self) -> TranslationCheckpoint | None: ...

    @property
    def event(self) -> InferenceEventSerializationSurfaceProtocol | None: ...

    @property
    def tracking_id(self) -> str: ...

    @property
    def excluded_universal_ids(self) -> frozenset[str]: ...

    @property
    def virtual_model_name(self) -> str | None: ...


class InferenceEventSerializationSurfaceProtocol(Protocol):
    @property
    def payload(self) -> dict[str, JSONValue]: ...


class OrchestrationContextPersistenceViewProtocol(ImageParameterSnapshotSurfaceProtocol, Protocol):
    @property
    def execution_generation(self) -> int: ...

    @property
    def translation_checkpoint(self) -> TranslationCheckpoint | None: ...

    @property
    def stream_retention_limits(self) -> OpenAIStreamRetentionLimits | None: ...

    @property
    def parameter_overrides(self) -> dict[str, dict[str, JSONValue]]: ...

    @property
    def virtual_model_name(self) -> str | None: ...

    @property
    def routing_key(self) -> str | None: ...

    @property
    def plugin_name(self) -> str | None: ...

    @property
    def request_payload(self) -> dict[str, JSONValue]: ...

    @property
    def request_event_type(self) -> str: ...

    @property
    def request_context_data(self) -> dict[str, JSONValue]: ...

    @property
    def required_capabilities(self) -> tuple[str, ...]: ...

    @property
    def required_modalities(self) -> tuple[str, ...]: ...

    @property
    def request_source(self) -> str | None: ...

    @property
    def delivery_mode(self) -> str | None: ...

    @property
    def excluded_universal_ids(self) -> frozenset[str]: ...

    @property
    def dedup_hash(self) -> str | None: ...

    @property
    def dedup_lead_task_id(self) -> str | None: ...

    @property
    def tracking_id(self) -> str: ...

    @property
    def queued_at(self) -> float: ...

    @property
    def priority_assignment(self) -> RequestPriorityAssignment: ...

    @property
    def is_requeued(self) -> bool: ...


class TaskTerminalFieldsProtocol(Protocol):
    @property
    def status(self) -> TaskStatus: ...

    @property
    def error_code(self) -> int | None: ...

    @property
    def error_type(self) -> str | None: ...

    @property
    def status_message(self) -> str | None: ...

    @property
    def error_message(self) -> str | None: ...

    @property
    def public_error_message(self) -> str | None: ...


class TaskSerializationSurfaceProtocol(TaskTerminalFieldsProtocol, Protocol):
    task_id: str
    task_type: TaskTypeId
    user_id: int
    owner_type: str
    owner_id: str
    cancellation_id: str
    created_at_ms: int
    updated_at_ms: int
    completed_at_ms: int | None
    ttl_ms: int | None
    poll_interval_ms: int
    progress_current: int | None
    progress_total: int | None
    progress_details: str | None
    cancellation_requested_at_ms: int | None
    metadata: FrozenJsonDict
    result: dict[str, JSONValue] | None

    @property
    def orchestration_context(self) -> OrchestrationContextSerializationSurfaceProtocol | None: ...

    @property
    def snapshot_tracking_id(self) -> str | None: ...

    @property
    def snapshot_excluded_universal_ids(self) -> frozenset[str] | None: ...

    @property
    def snapshot_virtual_model_name(self) -> str | None: ...

    @property
    def ttl_expires_at_ms(self) -> int | None: ...

    def progress_percent(self) -> float | None: ...
