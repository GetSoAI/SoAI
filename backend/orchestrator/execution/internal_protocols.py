"""SoAI - Orchestrator execution internal protocols [backend/orchestrator/execution/internal_protocols.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterable, Coroutine
from typing import TYPE_CHECKING, Protocol

from core.errors.error_types import ErrorType
from core.errors.payload import ErrorPublicPayload
from core.openai.stream_transcript.completion_evidence import ObservedCompletion
from core.plugins.protocols_instance import PluginInstanceProtocol
from core.tasks.execution_budget import ExecutionBudget
from core.tasks.task import Task
from orchestrator.execution.active_inferences import ActiveInferenceInfo
from orchestrator.execution.streaming_completion import StreamingCompletion

if TYPE_CHECKING:
    from contextlib import AsyncExitStack

    from core.streaming.stream_chunk import StreamChunk
    from core.studio.inference_progress import StudioInferenceProgress
    from core.types.json import JSONDict
    from orchestrator.execution.invocation_outcome import (
        DeferredExecutionFailure,
        ImageAttemptAuthorization,
        InferenceExecutionOutcome,
        RoutingRejection,
    )

__all__ = (
    "ActiveInferenceRegistryProtocol",
    "CancelTaskCallable",
    "DeliveryManagerProtocol",
    "ExecutorEngineProtocol",
    "InvocationAdmissionCallable",
    "ImageInvocationAdmissionCallable",
    "FailTaskCallable",
    "InferencePayloadPreparerProtocol",
    "InflightCancellationManagerProtocol",
    "OutcomeManagerProtocol",
    "ResultProcessorProtocol",
    "SucceedTaskCallable",
)


class ActiveInferenceRegistryProtocol(Protocol):
    async def register(self, tracking_id: str, info: ActiveInferenceInfo) -> None: ...

    async def pop(
        self, tracking_id: str, *, execution_task: asyncio.Task[InferenceExecutionOutcome]
    ) -> ActiveInferenceInfo | None: ...

    async def get(self, tracking_id: str) -> ActiveInferenceInfo | None: ...

    async def update_expected_task(self, task: Task) -> bool: ...

    async def update_progress(self, tracking_id: str) -> None: ...

    async def mark_plugin_response_complete(self, tracking_id: str) -> None: ...

    async def record_studio_progress(
        self,
        task: Task,
        progress: StudioInferenceProgress,
        *,
        closing_revision: int | None = None,
    ) -> bool: ...

    async def read_studio_progress(self, user_id: int, task_id: str) -> JSONDict | None: ...

    async def set_dispatch_time(self, tracking_id: str, dispatch_time: float) -> None: ...

    async def set_execution_limits(
        self,
        tracking_id: str,
        *,
        request_timeout: float,
        health_watchdog: float,
        execution_budget: ExecutionBudget | None = None,
    ) -> None: ...

    async def get_dispatch_time(self, tracking_id: str) -> float | None: ...

    async def list_for_plugin(self, plugin_name: str) -> list[ActiveInferenceInfo]: ...

    async def count_for_plugin(self, plugin_name: str) -> int: ...

    async def has_tracking_id(self, tracking_id: str) -> bool: ...

    async def tasks(self) -> list[asyncio.Task[InferenceExecutionOutcome]]: ...

    async def snapshot(self) -> list[JSONDict]: ...


class DeliveryManagerProtocol(Protocol):
    async def prepare_delivery(self, task: Task) -> tuple[Task, int | None]: ...

    async def clear_delivery_in_progress(self, task: Task, delivery_version: int) -> bool: ...


class InferencePayloadPreparerProtocol(Protocol):
    async def prepare_inference_payload_for_plugin(
        self,
        task: Task,
        plugin_name: str,
        model_info: JSONDict | None,
    ) -> JSONDict: ...


class ResultProcessorProtocol(Protocol):
    async def collect_translation_output(
        self,
        task: Task,
        model_info: JSONDict,
        result: JSONDict | AsyncIterable[StreamChunk],
        *,
        plugin_name: str,
        native_response: JSONDict | None = None,
    ) -> ObservedCompletion: ...

    def update_config(
        self,
        health_check_config: JSONDict,
        conservative_billing_threshold: float,
    ) -> None: ...

    def handle_unary_result(
        self,
        task: Task,
        model_info: JSONDict,
        result: JSONDict,
        *,
        plugin_name: str,
        record_completion_delivery: bool = True,
    ) -> JSONDict: ...

    async def handle_streaming_result(
        self,
        task: Task,
        model_info: JSONDict,
        result: AsyncIterable[StreamChunk],
        *,
        usage_reporting_requested: bool,
        plugin_name: str,
        replay_cleanup: AsyncExitStack | None = None,
    ) -> StreamingCompletion | JSONDict | None: ...

    async def buffer_stream_to_result(
        self,
        task: Task,
        model_info: JSONDict,
        result: AsyncIterable[StreamChunk],
        *,
        plugin_name: str,
    ) -> JSONDict: ...


class OutcomeManagerProtocol(Protocol):
    async def succeed_task(
        self,
        task: Task,
        *,
        result: JSONDict | None = None,
        is_streaming: bool = False,
        streaming_completion: StreamingCompletion | JSONDict | None = None,
    ) -> None: ...

    async def cancel_task(
        self,
        task: Task,
        reason: str,
        *,
        error_type: ErrorType = ErrorType.SERVER_ERROR,
    ) -> None: ...

    async def fail_task(
        self,
        task: Task,
        reason: str,
        *,
        allow_failover: bool = True,
        error_type: ErrorType = ErrorType.SERVER_ERROR,
        reason_is_public: bool = False,
        public_error: ErrorPublicPayload | None = None,
    ) -> None: ...

    async def fail_waiters(
        self,
        routing_key: str,
        reason: str,
        *,
        allow_failover: bool = True,
        error_type: ErrorType = ErrorType.SERVER_ERROR,
        public_error: ErrorPublicPayload | None = None,
    ) -> None: ...

    async def cancel_waiters(
        self,
        routing_key: str,
        reason: str,
        *,
        error_type: ErrorType = ErrorType.SERVER_ERROR,
    ) -> None: ...


class SucceedTaskCallable(Protocol):
    async def __call__(
        self,
        task: Task,
        *,
        result: JSONDict | None = None,
        is_streaming: bool = False,
        streaming_completion: StreamingCompletion | JSONDict | None = None,
    ) -> None: ...


class CancelTaskCallable(Protocol):
    async def __call__(
        self,
        task: Task,
        reason: str,
        *,
        error_type: ErrorType = ErrorType.SERVER_ERROR,
    ) -> None: ...


class FailTaskCallable(Protocol):
    async def __call__(
        self,
        task: Task,
        reason: str,
        *,
        allow_failover: bool = True,
        error_type: ErrorType = ErrorType.SERVER_ERROR,
        reason_is_public: bool = False,
        public_error: ErrorPublicPayload | None = None,
    ) -> None: ...


class ImageInvocationAdmissionCallable(Protocol):
    def __call__(
        self,
        task: Task,
        plugin_instance: PluginInstanceProtocol,
        model_info: JSONDict,
        *,
        image_attempt: ImageAttemptAuthorization,
    ) -> Coroutine[None, None, RoutingRejection | Task | DeferredExecutionFailure]: ...


class InvocationAdmissionCallable(Protocol):
    def __call__(
        self, task: Task, plugin_instance: PluginInstanceProtocol, model_info: JSONDict
    ) -> Coroutine[None, None, RoutingRejection | None]: ...


class ExecutorEngineProtocol(Protocol):
    def update_config(self, health_check_config: JSONDict) -> None: ...

    async def execute_task(
        self,
        task: Task,
        plugin_instance: PluginInstanceProtocol,
        model_info: JSONDict,
    ) -> InferenceExecutionOutcome: ...


class InflightCancellationManagerProtocol(Protocol):
    def cancel_inflight(
        self,
        info: ActiveInferenceInfo | None,
        *,
        prefix: str,
        reason: str,
    ) -> None: ...

    def fail_inflight(
        self,
        info: ActiveInferenceInfo | None,
        *,
        prefix: str,
        reason: str,
        allow_failover: bool,
        error_type: ErrorType,
    ) -> None: ...

    def has_cleanup_intent(self, tracking_id: str) -> bool: ...
