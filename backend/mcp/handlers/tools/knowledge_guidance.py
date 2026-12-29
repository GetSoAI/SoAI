"""SoAI - MCP Knowledge tool guidance helpers [backend/mcp/handlers/tools/knowledge_guidance.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.rag.knowledge_counts import count_processing_knowledge_documents, read_knowledge_count
from core.rag.knowledge_prompt_contract import KNOWLEDGE_PROMPT_UPLOAD_GUIDANCE
from core.types.json_value import coerce_json_dict
from mcp.protocol.types import MCPJSONRPCError

if TYPE_CHECKING:
    from core.types.json import JSONDict
    from mcp.rag.internal_protocols import MCPRAGInternalProtocol

__all__ = (
    "build_empty_knowledge_list_result",
    "require_knowledge_documents_for_operation",
    "require_knowledge_search_sources_for_operation",
)


async def require_knowledge_documents_for_operation(
    *,
    rag: MCPRAGInternalProtocol,
    conv_id: str,
    require_searchable: bool = True,
) -> JSONDict:
    raw_counts = await rag.database_files.get_rag_counts_for_conversation(conv_id)
    counts = coerce_json_dict(raw_counts)
    if counts is None:
        raise MCPJSONRPCError(-32603, "Knowledge document counts are unavailable.")
    document_count = read_knowledge_count(counts, "document_count")
    if document_count <= 0:
        raise MCPJSONRPCError(-32603, KNOWLEDGE_PROMPT_UPLOAD_GUIDANCE)
    if require_searchable and (
        read_knowledge_count(counts, "completed") <= 0
        or read_knowledge_count(counts, "chunk_count") <= 0
    ):
        raise MCPJSONRPCError(-32603, _build_processing_status_message(counts))
    return counts


async def require_knowledge_search_sources_for_operation(
    *,
    rag: MCPRAGInternalProtocol,
    conv_id: str,
    user_id: int,
) -> JSONDict:
    raw_counts = await rag.database_files.get_rag_counts_for_conversation(conv_id)
    counts = coerce_json_dict(raw_counts)
    if counts is None:
        raise MCPJSONRPCError(-32603, "Knowledge document counts are unavailable.")
    if (
        read_knowledge_count(counts, "completed") > 0
        and read_knowledge_count(counts, "chunk_count") > 0
    ):
        return counts
    linked_documents = await rag.database_files.get_active_linked_rag_documents(conv_id, user_id)
    if linked_documents:
        return counts
    if read_knowledge_count(counts, "document_count") <= 0:
        raise MCPJSONRPCError(-32603, KNOWLEDGE_PROMPT_UPLOAD_GUIDANCE)
    raise MCPJSONRPCError(-32603, _build_processing_status_message(counts))


def build_empty_knowledge_list_result() -> JSONDict:
    return {
        "documents": [],
        "count": 0,
        "guidance": KNOWLEDGE_PROMPT_UPLOAD_GUIDANCE,
    }


def _build_processing_status_message(counts: JSONDict) -> str:
    return (
        "Knowledge documents exist but are not searchable yet. "
        f"queued={read_knowledge_count(counts, 'queued')}, "
        f"processing={count_processing_knowledge_documents(counts)}, "
        f"completed={read_knowledge_count(counts, 'completed')}, "
        f"error={read_knowledge_count(counts, 'error')}, "
        f"searchable_chunks={read_knowledge_count(counts, 'chunk_count')}."
    )
