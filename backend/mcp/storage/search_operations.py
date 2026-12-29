"""SoAI - ChromaDB vector search with MMR reranking operations [backend/mcp/storage/search_operations.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.concurrency.bounded_blocking import run_bounded_blocking_call
from core.errors.exceptions import StateError
from core.serialization.json import normalize_for_json
from core.types.json_value import require_json_dict
from core.validation.requirements import require_nonempty_str
from mcp.storage.identifier_ranking import identifier_match
from mcp.storage.internal_protocols import MCPStorageProtocol
from mcp.storage.search_result_parsing import (
    SearchResultBatch,
    chunk_metadata_fields,
    distance_to_similarity,
    extract_query_results,
)
from mcp.storage.search_truth_filter import (
    filter_chroma_query_result_by_sqlite_truth,
    filter_similarity_results_by_sqlite_truth,
)

if TYPE_CHECKING:
    from core.files.database_types import RAGChunkRecord
    from core.types.json import JSONDict, JSONValue

__all__ = (
    "SearchCandidate",
    "SearchResultBatch",
    "chunk_metadata_fields",
    "cosine_similarity",
    "distance_to_similarity",
    "extract_query_results",
    "filter_chroma_query_result_by_sqlite_truth",
    "filter_similarity_results_by_sqlite_truth",
    "mmr_search",
    "query_chroma_similarity_results",
)

_MMR_CANDIDATE_REQUEST_LIMIT = 200
_MMR_SIMILARITY_CACHE_LIMIT = _MMR_CANDIDATE_REQUEST_LIMIT * (_MMR_CANDIDATE_REQUEST_LIMIT - 1) // 2


@dataclass(slots=True)
class SearchCandidate:
    content: str
    similarity: float
    embedding: list[float] | None
    metadata: JSONDict


async def query_chroma_similarity_results(
    storage: MCPStorageProtocol,
    *,
    conv_id: str,
    query: str,
    query_embedding: list[float],
    top_k: int,
    similarity_threshold: float,
    where_filter: dict[str, JSONValue] | None,
    length_mismatch_error: type[Exception],
) -> list[JSONDict]:
    rw_lock = await storage.get_chroma_rw_lock(conv_id)
    async with rw_lock.read_lock():
        collection_name = await storage.chroma.resolve_active_collection_name(conv_id)
        query_timeout = storage.config.get_int("TOOLS.RAG.CHROMA_QUERY_TIMEOUT_SEC")
        raw_result = await storage.chroma.query(
            conv_id=conv_id,
            collection_name=collection_name,
            query_embeddings=[query_embedding],
            n_results=min(max(top_k * 3, top_k), 200),
            where=where_filter,
            include=["documents", "metadatas", "distances"],
            timeout_sec=float(max(1, int(query_timeout))),
        )
        normalized = normalize_for_json(raw_result)
        if normalized is None:
            results = None
        else:
            results = require_json_dict(normalized, label="chroma_query_result")
    batch = extract_query_results(results)
    filtered_results = await filter_similarity_results_by_sqlite_truth(
        storage,
        batch=batch,
        similarity_threshold=similarity_threshold,
        length_mismatch_error=length_mismatch_error,
    )
    matches = identifier_match(query)
    if matches is not None:
        filtered_results.sort(key=lambda result: matches(result.get("content")), reverse=True)
    return filtered_results[:top_k]


def cosine_similarity(
    vector1: list[float],
    vector2: list[float],
    *,
    norm_by_candidate: list[float | None] | None = None,
    vector1_index: int = 0,
    vector2_index: int = 0,
) -> float:
    dot_product = sum(
        (value_a * value_b for value_a, value_b in zip(vector1, vector2, strict=False)),
    )
    norm1 = norm_by_candidate[vector1_index] if norm_by_candidate is not None else None
    if norm1 is None:
        norm1 = math.sqrt(sum(value * value for value in vector1))
        if norm_by_candidate is not None:
            norm_by_candidate[vector1_index] = norm1
    norm2 = norm_by_candidate[vector2_index] if norm_by_candidate is not None else None
    if norm2 is None:
        norm2 = math.sqrt(sum(value * value for value in vector2))
        if norm_by_candidate is not None:
            norm_by_candidate[vector2_index] = norm2
    if norm1 == 0 or norm2 == 0:
        return 0.0
    return dot_product / (norm1 * norm2)


async def mmr_search(
    self: MCPStorageProtocol,
    conv_id: str,
    query: str,
    query_embedding: list[float],
    top_k: int,
    similarity_threshold: float,
    document_id: str | None = None,
    lambda_mult: float = 0.5,
) -> JSONDict:
    candidates_k = min(top_k * 6, _MMR_CANDIDATE_REQUEST_LIMIT)

    rw_lock = await self.get_chroma_rw_lock(conv_id)
    async with rw_lock.read_lock():
        collection_name = await self.chroma.resolve_active_collection_name(conv_id)
        query_timeout = self.config.get_int("TOOLS.RAG.CHROMA_QUERY_TIMEOUT_SEC")
        where_filter: dict[str, JSONValue] | None = (
            {"document_id": document_id} if document_id else None
        )
        raw_result = await self.chroma.query(
            conv_id=conv_id,
            collection_name=collection_name,
            query_embeddings=[query_embedding],
            n_results=candidates_k,
            where=where_filter,
            include=["documents", "metadatas", "distances", "embeddings"],
            timeout_sec=float(max(1, int(query_timeout))),
        )
    batch = await run_bounded_blocking_call(self.retrieval_pool, _normalize_mmr_batch, raw_result)
    chunk_ids = [require_nonempty_str(chunk_id, field="mmr.chunk_id") for chunk_id in batch.ids]
    truth_rows = await self.database_files.get_rag_chunks_by_ids_completed(chunk_ids)
    return await run_bounded_blocking_call(
        self.retrieval_pool,
        _rank_mmr_candidates,
        query,
        batch,
        chunk_ids,
        truth_rows,
        top_k,
        similarity_threshold,
        lambda_mult,
    )


def _normalize_mmr_batch(raw_result: JSONDict | None) -> SearchResultBatch:
    normalized = normalize_for_json(raw_result)
    if normalized is not None and not isinstance(normalized, dict):
        raise StateError("Chroma query returned non-JSON data.")
    return extract_query_results(normalized)


def _rank_mmr_candidates(
    query: str,
    batch: SearchResultBatch,
    chunk_ids: list[str],
    truth_rows: list[RAGChunkRecord],
    top_k: int,
    similarity_threshold: float,
    lambda_mult: float,
) -> JSONDict:
    truth_by_id = {row["id"]: row for row in truth_rows}
    candidates: list[SearchCandidate] = []
    for index, chunk_id in enumerate(chunk_ids):
        truth = truth_by_id.get(chunk_id)
        if truth is None:
            continue
        raw_metadata = batch.metadatas[index] if index < len(batch.metadatas) else None
        metadata = raw_metadata if isinstance(raw_metadata, dict) else {}
        raw_distance = batch.distances[index] if index < len(batch.distances) else None
        distance = float(raw_distance) if isinstance(raw_distance, int | float) else 0.0
        raw_embedding = batch.embeddings[index] if index < len(batch.embeddings) else None
        embedding: list[float] | None = None
        if isinstance(raw_embedding, list) and raw_embedding:
            numeric_values = [
                float(value) for value in raw_embedding if isinstance(value, int | float)
            ]
            if len(numeric_values) == len(raw_embedding):
                embedding = numeric_values
        candidates.append(
            SearchCandidate(
                content=truth["content"],
                similarity=distance_to_similarity(distance),
                embedding=embedding,
                metadata=chunk_metadata_fields(metadata),
            ),
        )
    selected: list[tuple[int, SearchCandidate]] = []
    remaining = list(enumerate(candidates))
    similarity_by_pair: dict[tuple[int, int], float] | None = (
        {} if len(candidates) > _MMR_CANDIDATE_REQUEST_LIMIT else None
    )
    memoized_prefixes: list[tuple[int, float]] = []
    norm_by_candidate: list[float | None] = []
    if top_k > 1 and len(candidates) <= _MMR_CANDIDATE_REQUEST_LIMIT:
        memoized_prefixes = [(0, 0.0)] * len(candidates)
        norm_by_candidate = [None] * len(candidates)
    matches = identifier_match(query)
    exact = {
        index
        for index, candidate in remaining
        if matches is not None
        and candidate.similarity >= similarity_threshold
        and matches(candidate.content)
    }
    while len(selected) < top_k and remaining:
        best_score, best_index = (-float("inf"), 0)
        for remaining_index, (candidate_index, candidate) in enumerate(remaining):
            if exact and candidate_index not in exact:
                continue
            relevance = candidate.similarity
            prefix_length, max_sim_to_selected = (
                memoized_prefixes[candidate_index] if memoized_prefixes else (0, 0.0)
            )
            if selected and candidate.embedding is not None:
                for selection_position in range(prefix_length, len(selected)):
                    selection_index, selection = selected[selection_position]
                    if selection.embedding is not None:
                        if similarity_by_pair is None:
                            similarity = cosine_similarity(
                                candidate.embedding,
                                selection.embedding,
                                norm_by_candidate=norm_by_candidate,
                                vector1_index=candidate_index,
                                vector2_index=selection_index,
                            )
                        else:
                            pair = (candidate_index, selection_index)
                            cached_similarity = similarity_by_pair.get(pair)
                            if cached_similarity is None:
                                similarity = cosine_similarity(
                                    candidate.embedding, selection.embedding
                                )
                                if len(similarity_by_pair) < _MMR_SIMILARITY_CACHE_LIMIT:
                                    similarity_by_pair[pair] = similarity
                            else:
                                similarity = cached_similarity
                        max_sim_to_selected = max(
                            max_sim_to_selected,
                            similarity,
                        )
                    if memoized_prefixes:
                        memoized_prefixes[candidate_index] = (
                            selection_position + 1,
                            max_sim_to_selected,
                        )
            mmr_score = lambda_mult * relevance - (1 - lambda_mult) * max_sim_to_selected
            if mmr_score > best_score:
                best_score, best_index = (mmr_score, remaining_index)
        best_candidate_index, best_candidate = remaining.pop(best_index)
        exact.discard(best_candidate_index)
        if best_candidate.similarity >= similarity_threshold:
            selected.append((best_candidate_index, best_candidate))
        elif not selected:
            break
    filtered_results: list[JSONDict] = []
    for _, result_entry in selected:
        filtered_results.append(
            {
                "content": result_entry.content,
                "similarity": result_entry.similarity,
                **result_entry.metadata,
            },
        )
    return {
        "query": query,
        "results": filtered_results,
        "count": len(filtered_results),
    }
