"""SoAI - WebUI knowledge attachment state values [backend/core/attachments/knowledge_attachment_states.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.types.json import JSONValue

__all__ = (
    "KNOWLEDGE_ACTIVE_ATTACHMENT_STATES",
    "knowledge_attachment_submission_is_pending",
    "KNOWLEDGE_DRAFT_ATTACHMENT_STATE",
    "KNOWLEDGE_RECLAIMABLE_ATTACHMENT_STATES",
    "KNOWLEDGE_UNUSED_ATTACHMENT_STATE",
)

KNOWLEDGE_DRAFT_ATTACHMENT_STATE = "draft"
KNOWLEDGE_UNUSED_ATTACHMENT_STATE = "unused"
KNOWLEDGE_RECLAIMABLE_ATTACHMENT_STATES: frozenset[str] = frozenset(
    (KNOWLEDGE_DRAFT_ATTACHMENT_STATE, "queued"),
)
KNOWLEDGE_ACTIVE_ATTACHMENT_STATES: frozenset[str] = frozenset(
    (KNOWLEDGE_DRAFT_ATTACHMENT_STATE, "queued", "committed"),
)


def knowledge_attachment_submission_is_pending(
    *, task_id: JSONValue, processing_state: JSONValue, operation_type: JSONValue
) -> bool:
    return task_id is None and processing_state == "pending" and operation_type == "added"
