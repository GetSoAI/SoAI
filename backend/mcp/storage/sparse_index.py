"""SoAI - MCP storage sparse index operations [backend/mcp/storage/sparse_index.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
from functools import partial
from typing import TYPE_CHECKING

from core.concurrency.joined_thread_call import run_joined_thread_call
from core.errors.exception_logging import log_handled_exception
from core.errors.exceptions import InsufficientDiskSpaceError, ValidationError
from core.errors.recoverable_exceptions import RECOVERABLE_EXCEPTIONS
from core.files.operations import remove_if_exists
from core.files.rag_chunk_identity import build_rag_index_chunk_id_prefix
from core.filesystem.async_queries import async_path_exists
from core.hardware.reservation_claims import claim_reserved_write
from core.logging.trace import get_logger
from core.rag.config_metadata import (
    normalize_rag_bm25_settings,
    parse_rag_config_metadata_value,
)
from core.rag.sparse_index_errors import SparseIndexRebuildRequiredError
from mcp.rag.indexing.sqlite_fts import SQLiteFTS5BM25Index
from mcp.storage.chroma_naming import collection_prefix_from_conv_id
from mcp.storage.chunk_storage_reservations import encoded_sparse_index_payload_size

if TYPE_CHECKING:
    from core.files.database_types import RAGConversationChunkPreview
    from core.hardware.protocols_storage import StorageManagerProtocol
    from mcp.storage.internal_protocols import MCPStorageProtocol

__all__ = (
    "SPARSE_INDEX_DELETE_REPAIR_EXCEPTIONS",
    "rebuild_sparse_index",
    "remove_sparse_document_chunks",
    "sparse_index_root_dir",
    "sparse_search",
    "sqlite_sparse_index_path",
)

LOGGER_NAME = "SoAI.mcp.storage.sparse_index"
OPERATION_INVALIDATE_SPARSE_INDEX_AFTER_DELETE = "mcp.rag.delete_document.sparse_index.unlink"
SPARSE_INDEX_DELETE_REPAIR_EXCEPTIONS: tuple[type[Exception], ...] = (
    InsufficientDiskSpaceError,
    *RECOVERABLE_EXCEPTIONS,
)


def sparse_index_root_dir(storage: MCPStorageProtocol) -> str:
    root = storage.config.get_str("TOOLS.RAG.SPARSE_INDEX_DIR")
    if not isinstance(root, str) or not root.strip():
        raise ValidationError("TOOLS.RAG.SPARSE_INDEX_DIR must be configured.")
    return storage.files.resolve_path(root)


def sqlite_sparse_index_path(storage: MCPStorageProtocol, conv_id: str) -> str:
    return os.path.join(
        sparse_index_root_dir(storage),
        f"{collection_prefix_from_conv_id(conv_id)}.sqlite3",
    )


async def _resolve_sparse_index(
    storage: MCPStorageProtocol, conv_id: str, path: str
) -> SQLiteFTS5BM25Index:
    config = await storage.database_files.get_rag_config(conv_id)
    metadata = parse_rag_config_metadata_value(config.get("config_metadata")) if config else {}
    settings = normalize_rag_bm25_settings(metadata)
    return SQLiteFTS5BM25Index(
        db_path=path,
        tokenizer=settings["tokenizer"],
        stopwords_mode=settings["stopwords"],
    )


def _rebuild_sparse_index_with_reservation(
    storage_manager: StorageManagerProtocol,
    conv_id: str,
    index: SQLiteFTS5BM25Index,
    rows: list[RAGConversationChunkPreview],
) -> None:
    documents = [(row["id"].strip(), row["content"]) for row in rows]
    required_bytes = encoded_sparse_index_payload_size(documents=documents)
    with (
        storage_manager.reserve_disk_space(
            path=index.db_path,
            required_bytes=required_bytes,
            operation="mcp.storage.sparse_index.rebuild",
            details={"conv_id": conv_id},
        ) as reservation,
        claim_reserved_write(reservation, size_bytes=required_bytes),
    ):
        index.rebuild(documents)


async def _rebuild_sparse_index_locked(
    storage: MCPStorageProtocol,
    conv_id: str,
    index: SQLiteFTS5BM25Index,
) -> None:
    rows = await storage.database_files.get_rag_chunks_for_conversation(conv_id)
    await run_joined_thread_call(
        _rebuild_sparse_index_with_reservation,
        storage.storage_manager,
        conv_id,
        index,
        rows,
        task_name="rag-sparse-index-rebuild",
        pool=storage.retrieval_pool,
        retain_resources_until_complete=True,
    )


async def rebuild_sparse_index(storage: MCPStorageProtocol, conv_id: str) -> None:
    path = sqlite_sparse_index_path(storage, conv_id)
    lock = await storage.get_sparse_index_lock(conv_id)
    async with lock:
        index = await _resolve_sparse_index(storage, conv_id, path)
        await _rebuild_sparse_index_locked(storage, conv_id, index)


async def sparse_search(
    storage: MCPStorageProtocol,
    conv_id: str,
    query: str,
    top_k: int,
    document_id: str | None = None,
) -> list[tuple[str, float]]:
    path = sqlite_sparse_index_path(storage, conv_id)
    prefix = build_rag_index_chunk_id_prefix(document_id) if document_id is not None else None
    lock = await storage.get_sparse_index_lock(conv_id)
    async with lock:
        index = await _resolve_sparse_index(storage, conv_id, path)
        expected = await storage.database_files.get_rag_completed_chunk_count(conv_id)
        search = partial(index.search, query, top_k, prefix)
        try:
            return await run_joined_thread_call(
                partial(search, expected_chunk_count=expected),
                task_name="rag-sparse-index-search",
                pool=storage.retrieval_pool,
                retain_resources_until_complete=True,
            )
        except SparseIndexRebuildRequiredError:
            await _rebuild_sparse_index_locked(storage, conv_id, index)
            return await run_joined_thread_call(
                search,
                task_name="rag-sparse-index-search",
                pool=storage.retrieval_pool,
                retain_resources_until_complete=True,
            )


async def remove_sparse_document_chunks(
    storage: MCPStorageProtocol, conv_id: str, chunk_ids: list[str]
) -> None:
    path = sqlite_sparse_index_path(storage, conv_id)
    lock = await storage.get_sparse_index_lock(conv_id)
    async with lock:
        if not await async_path_exists(path):
            return
        try:
            index = await _resolve_sparse_index(storage, conv_id, path)
            expected = await storage.database_files.get_rag_completed_chunk_count(conv_id)
            try:
                await run_joined_thread_call(
                    partial(index.remove_documents, expected_chunk_count=expected),
                    chunk_ids,
                    task_name="rag-sparse-index-remove",
                    pool=storage.retrieval_pool,
                    retain_resources_until_complete=True,
                )
            except SparseIndexRebuildRequiredError:
                await _rebuild_sparse_index_locked(storage, conv_id, index)
        except SPARSE_INDEX_DELETE_REPAIR_EXCEPTIONS:
            try:
                await run_joined_thread_call(
                    remove_if_exists,
                    path,
                    task_name="rag-sparse-index-invalidate",
                    pool=storage.retrieval_pool,
                    retain_resources_until_complete=True,
                )
            except OSError as exception:
                log_handled_exception(
                    get_logger(LOGGER_NAME),
                    exception,
                    message="Failed to invalidate the sparse index after document deletion.",
                    operation=OPERATION_INVALIDATE_SPARSE_INDEX_AFTER_DELETE,
                    details={"conv_id": conv_id},
                    level="warning",
                )
            raise
