"""SoAI - MCP storage reranking operations [backend/mcp/storage/reranking.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

import httpx2

from core.concurrency.bounded_blocking import run_bounded_blocking_call
from core.concurrency.deadlines import deadline_after, wait_for_hard_deadline
from core.config.byte_sizes import MIB_BYTES
from core.config.numeric import coerce_positive_int
from core.errors.exceptions import RateLimitError, SoAITimeoutError, ValidationError
from core.errors.external_service_exception import ExternalServiceError
from core.network.errors import NetworkPolicyResolutionError
from core.rag.reranking_providers import (
    DEFAULT_RERANK_PROVIDER,
    RerankProvider,
    normalize_rerank_model,
    resolve_rerank_provider,
)
from core.runtime.network_policy import require_online_mode
from core.serialization.json import serialize_json_compact_stable_strict
from core.serialization.json_parsing import MAX_JSON_NESTING_DEPTH, parse_strict_json
from core.timing.constants import INTERACTIVE_TIMEOUT_SEC
from core.types.json import JSONDict, JSONValue
from core.validation.strict_numbers import require_finite_float_strict, require_int_in_range_strict
from core.validation.strings import coerce_optional_trimmed_str
from mcp.storage.identifier_ranking import identifier_match
from mcp.tools.http_request_response_payload import read_response_body_with_limit

if TYPE_CHECKING:
    from core.concurrency.bounded_blocking import BoundedBlockingPool
    from core.concurrency.protocols import CancellationTokenProtocol
    from core.runtime.protocols import RuntimeFlagsViewProtocol

__all__ = ("rerank_results",)

_INVALID_RESPONSE = "Reranking provider returned an invalid response."


def _serialize_request(
    provider: RerankProvider,
    query: str,
    model: str,
    documents: list[str],
) -> bytes:
    candidates: list[JSONValue] = []
    if provider.document_objects:
        candidates.extend({"text": document} for document in documents)
    else:
        candidates.extend(documents)
    payload: JSONDict = {
        "query": query,
        "model": model,
        provider.documents_field: candidates,
        provider.limit_field: len(documents),
    }
    if provider.return_documents_field is not None:
        payload[provider.return_documents_field] = False
    return serialize_json_compact_stable_strict(payload).encode("ascii")


def _validate_status(status: int, provider_name: str) -> None:
    if status == 200:
        return
    details: JSONDict = {"provider": provider_name, "provider_status": status}
    if status in (408, 504):
        raise SoAITimeoutError("Reranking provider timed out.", details=details)
    if status == 429:
        raise RateLimitError("Reranking provider rate limit reached.", details=details)
    raise ExternalServiceError("Reranking provider request failed.", details=details)


def _parse_ranked_scores(
    body: bytes, provider: RerankProvider, documents: list[str], query: str, top_n: int
) -> list[tuple[int, float]]:
    candidate_count = len(documents)
    payload = parse_strict_json(
        body,
        field="reranking response",
        max_depth=MAX_JSON_NESTING_DEPTH,
        strict_utf8=True,
        reject_duplicate_keys=True,
    )
    ranked = payload.get(provider.results_field) if isinstance(payload, dict) else None
    if not isinstance(ranked, list) or len(ranked) > candidate_count:
        raise ValidationError(_INVALID_RESPONSE)
    seen: set[int] = set()
    selected: list[tuple[int, float]] = []
    for row in ranked:
        if not isinstance(row, dict):
            raise ValidationError(_INVALID_RESPONSE)
        index = require_int_in_range_strict(
            row.get("index"),
            minimum=0,
            maximum=candidate_count - 1,
            error_message=_INVALID_RESPONSE,
        )
        score = require_finite_float_strict(
            row.get(provider.score_field), error_message=_INVALID_RESPONSE
        )
        if index in seen:
            raise ValidationError(_INVALID_RESPONSE)
        seen.add(index)
        selected.append((index, score))
    matches = identifier_match(query)
    if matches is not None:
        selected.sort(key=lambda item: matches(documents[item[0]]), reverse=True)
    return selected[:top_n]


async def rerank_results(
    runtime_flags: RuntimeFlagsViewProtocol,
    query: str,
    results: list[JSONDict],
    rerank_config: JSONDict,
    *,
    http_client: httpx2.AsyncClient,
    retrieval_pool: BoundedBlockingPool,
    token: CancellationTokenProtocol | None = None,
) -> list[JSONDict]:
    if not results:
        return results
    provider_name = str(rerank_config.get("rerank_provider") or "").strip().lower()
    provider_name = provider_name or DEFAULT_RERANK_PROVIDER
    provider = resolve_rerank_provider(provider_name)
    if provider is None:
        raise ValidationError("Unsupported rerank_provider.")
    model_value = rerank_config.get("rerank_model")
    model = coerce_optional_trimmed_str(model_value if isinstance(model_value, str) else None)
    api_key = str(rerank_config.get("rerank_api_key") or "").strip()
    if not api_key:
        raise ValidationError(f"Reranking provider '{provider_name}' requires rerank_api_key.")
    require_online_mode(runtime_flags, source="Reranking API call")
    model_alias = model.lower() if model else provider_name
    if model_alias != provider_name and resolve_rerank_provider(model_alias) is not None:
        raise ValidationError("Reranking model names a different provider. Set an explicit model.")
    if model is None or model_alias == provider_name:
        model = provider.default_model
    model = normalize_rerank_model(provider_name, model)
    top_n = min(
        coerce_positive_int(rerank_config.get("rerank_top_n", len(results)), default=len(results)),
        len(results),
    )
    headers = {"Accept": "application/json", "Content-Type": "application/json"}
    if provider.api_version is not None:
        headers.update({"Api-Key": api_key, "X-Pinecone-Api-Version": provider.api_version})
    else:
        headers["Authorization"] = f"Bearer {api_key}"
    if token is not None:
        token.raise_if_cancelled()
    deadline = deadline_after(INTERACTIVE_TIMEOUT_SEC)
    documents = [str(result.get("content") or "") for result in results]
    details: JSONDict = {"provider": provider_name}
    try:
        content = await wait_for_hard_deadline(
            deadline.deadline_monotonic,
            lambda remaining: run_bounded_blocking_call(
                retrieval_pool,
                _serialize_request,
                provider,
                query,
                model,
                documents,
                total_timeout_sec=remaining,
            ),
        )
        if token is not None:
            token.raise_if_cancelled()
        remaining = deadline.remaining_seconds()
        if remaining <= 0:
            raise TimeoutError()
        async with (
            asyncio.timeout(remaining),
            http_client.stream(
                "POST", provider.url, content=content, headers=headers, follow_redirects=False
            ) as response,
        ):
            _validate_status(response.status_code, provider_name)
            body, truncated = await read_response_body_with_limit(
                response, max_response_bytes=MIB_BYTES
            )
        if truncated:
            raise ExternalServiceError(
                "Reranking provider response exceeded its size limit.", details=details
            )
        if token is not None:
            token.raise_if_cancelled()
        try:
            scores = await wait_for_hard_deadline(
                deadline.deadline_monotonic,
                lambda remaining: run_bounded_blocking_call(
                    retrieval_pool,
                    _parse_ranked_scores,
                    body,
                    provider,
                    documents,
                    query,
                    top_n,
                    total_timeout_sec=remaining,
                ),
            )
        except (ValidationError, ValueError) as exception:
            raise ExternalServiceError(_INVALID_RESPONSE, details=details) from exception
        if token is not None:
            token.raise_if_cancelled()
        ranked: list[JSONDict] = [
            {
                **results[index],
                "similarity": score,
                "original_similarity": results[index].get("similarity", 0),
                "rerank_position": position,
            }
            for position, (index, score) in enumerate(scores, start=1)
        ]
        if deadline.expired():
            raise TimeoutError()
        return ranked
    except (TimeoutError, httpx2.TimeoutException) as exception:
        raise SoAITimeoutError("Reranking provider timed out.", details=details) from exception
    except (httpx2.RequestError, httpx2.InvalidURL, NetworkPolicyResolutionError) as exception:
        raise ExternalServiceError(
            "Reranking provider request failed.", details=details
        ) from exception
