"""SoAI - Core database request models for task persistence [backend/core/database/task_requests.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from core.orchestrator.request_priority import RequestPriority
from core.runtime.request_sources import RequestSource

if TYPE_CHECKING:
    from core.concurrency.deadlines import MonotonicDeadline
    from core.concurrency.protocols import CancellationTokenProtocol
    from core.types.json import JSONDict

__all__ = (
    "ConversationInteractionCheckpointRequest",
    "CreateDurableInferenceTaskRequest",
    "CreateUnifiedTaskRequest",
    "DurableQueueClaim",
    "DurableQueueClaimResult",
    "DurableQueueRejection",
    "DurableQueueRecoveryResult",
    "DurableQueueItemRequest",
    "LocalImageAdmissionRequest",
    "LocalImageUploadAdoption",
    "UnifiedTaskFinalizationWriteResult",
    "UnifiedTaskQueryRequest",
    "durable_queue_claim_scheduling_key",
)


@dataclass(frozen=True, slots=True)
class ConversationInteractionCheckpointRequest:
    input_id: str
    conv_id: str
    user_id: int
    claim_generation: int
    claim_owner: str
    server_boot_id: str
    interaction_type: str
    suspension_phase: str
    iteration_index: int
    turn_id: str
    tool_call_id: str
    argument_hash: str | None
    reply_token: str
    focus_nonce: str
    expires_at_ms: int


@dataclass(frozen=True, slots=True)
class CreateUnifiedTaskRequest:
    task_id: str
    task_type: str
    status: str
    user_id: int
    owner_id: str
    owner_type: str
    ttl_ms: int | None
    poll_interval_ms: int
    progress_total: int | None
    metadata: str | None
    cancellation_id: str
    orchestration_state: str | None = None
    status_message: str | None = None
    max_concurrent: int | None = None
    interaction_checkpoint: ConversationInteractionCheckpointRequest | None = None


@dataclass(frozen=True, slots=True)
class DurableQueueClaim:
    task_id: str
    priority_order_at_ms: int
    enqueue_seq: int


@dataclass(frozen=True, slots=True)
class DurableQueueRejection:
    task_id: str
    previous_status: str
    deadline_expired: bool = False


@dataclass(frozen=True, slots=True)
class DurableQueueClaimResult:
    claims: tuple[DurableQueueClaim, ...] = ()
    rejected: tuple[DurableQueueRejection, ...] = ()


@dataclass(frozen=True, slots=True)
class DurableQueueRecoveryResult:
    recovered_count: int = 0
    rejected: tuple[DurableQueueRejection, ...] = ()
    prefetched_by_plugin: dict[RequestPriority, dict[str | None, int]] = field(
        default_factory=dict[RequestPriority, dict[str | None, int]]
    )

    def claim_window(
        self,
        priority: RequestPriority,
        local_counts: dict[RequestPriority, int],
        window: int,
        parallel_plugins: int,
    ) -> tuple[int, tuple[str, ...], bool]:
        counts = self.prefetched_by_plugin.get(priority, {})
        local = local_counts[priority]
        remaining = window - max(local, sum(counts.values()))
        if parallel_plugins <= 1 or local >= window or remaining < 0:
            return max(0, remaining), (), False
        plugins = tuple(plugin for plugin in counts if plugin)
        lanes = min(parallel_plugins, window)
        reserved = max(0, lanes - max(1, len(plugins)))
        if reserved and remaining <= reserved and counts:
            if remaining == 0 and None in counts:
                return 0, (), False
            return 1, plugins, True
        represented = tuple(
            plugin
            for plugin, count in counts.items()
            if plugin and count * parallel_plugins >= window
        )
        return max(0, remaining - reserved), represented, False


@dataclass(frozen=True, slots=True)
class UnifiedTaskFinalizationWriteResult:
    updated: bool
    current_status: str | None
    completed_at_ms: int | None
    committed_result: JSONDict | None = None
    knowledge_attachment_updates: tuple[JSONDict, ...] = ()


def durable_queue_claim_scheduling_key(
    claim: DurableQueueClaim,
) -> tuple[int, int, str]:
    return (claim.priority_order_at_ms, claim.enqueue_seq, claim.task_id)


@dataclass(frozen=True, slots=True)
class DurableQueueItemRequest:
    task_id: str
    phase: str
    routing_key: str
    available_at_ms: int
    request_source: RequestSource
    delivery_mode: str
    request_priority: RequestPriority
    priority_order_at_ms: int
    plugin_name: str | None = None
    lease_owner: str | None = None
    lease_expires_at_ms: int | None = None
    attempt_count: int = 0
    dedup_hash: str | None = None
    dedup_lead_task_id: str | None = None


@dataclass(frozen=True, slots=True)
class CreateDurableInferenceTaskRequest:
    task: CreateUnifiedTaskRequest
    queue_item: DurableQueueItemRequest


@dataclass(frozen=True, slots=True)
class LocalImageUploadAdoption:
    expected_state: JSONDict | None
    expected_status: str


@dataclass(frozen=True, slots=True)
class LocalImageAdmissionRequest:
    inference: CreateDurableInferenceTaskRequest
    admission_deadline: MonotonicDeadline
    cancellation: CancellationTokenProtocol
    adoption: LocalImageUploadAdoption | None = None


@dataclass(frozen=True, slots=True)
class UnifiedTaskQueryRequest:
    user_id: int | None = None
    status: str | None = None
    task_type: str | None = None
    owner_type: str | None = None
    owner_id: str | None = None
    cancellation_id: str | None = None
    active_only: bool = False
    exclude_cancellation_requested: bool = False
    limit: int = 100
    offset: int = 0
