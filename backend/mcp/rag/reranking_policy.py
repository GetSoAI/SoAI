"""SoAI - RAG reranking policy shared across search paths [backend/mcp/rag/reranking_policy.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from core.concurrency.cancellation_cleanup import (
    current_task_has_pending_cancellation,
    uncancel_then_cleanup,
)
from core.concurrency.ephemeral_tasks import create_ephemeral_task
from core.concurrency.task_groups import cancel_and_await
from core.concurrency.wait_race import wait_for_first_completed_tasks
from core.errors.exception_logging import log_handled_exception
from core.errors.exceptions import RateLimitError, SoAIError, SoAITimeoutError
from core.errors.public_projection import project_public_error_code
from core.errors.recoverable_exceptions import RECOVERABLE_EXCEPTIONS
from core.network.errors import NetworkPolicyDeniedError
from mcp.storage.reranking import rerank_results

if TYPE_CHECKING:
    from collections.abc import Coroutine

    from core.concurrency.protocols import CancellationTokenProtocol
    from core.logging.protocols import LoggerProtocol
    from core.types.json import JSONDict
    from mcp.rag.internal_protocols import MCPRAGSearchContextProtocol

__all__ = ("rerank_if_enabled",)

_RERANKING_FAILURES: tuple[type[Exception], ...] = (
    NetworkPolicyDeniedError,
    *RECOVERABLE_EXCEPTIONS,
)


async def _await_reranking_with_token(
    request: Coroutine[None, None, list[JSONDict]],
    token: CancellationTokenProtocol,
) -> list[JSONDict]:
    operation = create_ephemeral_task(request, name="rag-rerank-request", log_exceptions=False)
    watcher: asyncio.Task[None] | None = None
    try:
        watcher = create_ephemeral_task(
            token.wait(), name="rag-rerank-cancellation", log_exceptions=False
        )
        tasks: set[asyncio.Task[list[JSONDict] | None]] = {operation, watcher}
        completed = await wait_for_first_completed_tasks(tasks, cancel_pending=False)
        if watcher in completed:
            watcher.result()
    finally:
        await uncancel_then_cleanup(
            cancel_and_await((operation, watcher)),
            retain_resources_until_complete=True,
        )
        if current_task_has_pending_cancellation():
            raise asyncio.CancelledError()
    token.raise_if_cancelled()
    return operation.result()


def _project_degradation(exception: Exception) -> JSONDict:
    details = exception.details if isinstance(exception, SoAIError) else None
    provider_status = details.get("provider_status") if details is not None else None
    if isinstance(exception, NetworkPolicyDeniedError):
        code = "reranking_egress_denied"
        message = "Network policy blocked the reranking provider. Check outbound access."
    elif provider_status in (401, 403):
        code = "reranking_credentials_rejected"
        message = "The reranking provider rejected access. Check the provider key and permissions."
    elif isinstance(exception, RateLimitError):
        code = "reranking_rate_limited"
        message = "The reranking provider rate limit was reached. Try again later."
    elif isinstance(exception, SoAITimeoutError | TimeoutError):
        code = "reranking_timed_out"
        message = "Reranking timed out. Try again."
    else:
        code = "reranking_unavailable"
        message = "Reranking is unavailable. Check the provider and try again."
    error = project_public_error_code(
        code=code,
        message=message,
        trace_id=exception.trace_id if isinstance(exception, SoAIError) else None,
    )
    outcome: JSONDict = {"status": "degraded", "code": error.code, "message": error.message}
    if error.trace_id:
        outcome["trace_id"] = error.trace_id
    return outcome


async def rerank_if_enabled(
    *,
    context: MCPRAGSearchContextProtocol,
    logger: LoggerProtocol,
    query: str,
    search_result: JSONDict,
    rerank_config: JSONDict,
    operation: str,
    failure_details: JSONDict,
    token: CancellationTokenProtocol | None = None,
) -> JSONDict:
    raw_results = search_result.get("results")
    if not rerank_config.get("rerank_enabled") or not isinstance(raw_results, list):
        return search_result
    results = [item for item in raw_results if isinstance(item, dict)]
    if not results:
        return search_result
    if token is not None:
        token.raise_if_cancelled()
    request = rerank_results(
        context.mcp_search.runtime_flags,
        query,
        results,
        rerank_config,
        http_client=context.http_client,
        retrieval_pool=context.storage.retrieval_pool,
        token=token,
    )
    try:
        ranked = (
            await request if token is None else await _await_reranking_with_token(request, token)
        )
    except _RERANKING_FAILURES as exception:
        if token is not None:
            token.raise_if_cancelled()
        provider_details = exception.details if isinstance(exception, SoAIError) else {}
        log_handled_exception(
            logger,
            exception,
            message="Reranking failed; returning un-reranked results (non-critical).",
            operation=operation,
            details={**(provider_details or {}), **failure_details},
            level="debug",
        )
        return {**search_result, "reranking": _project_degradation(exception)}
    return {**search_result, "results": ranked, "count": len(ranked)}
