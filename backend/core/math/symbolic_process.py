"""SoAI - Bounded symbolic math evaluation through a child process [backend/core/math/symbolic_process.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import sys
from functools import partial
from typing import TYPE_CHECKING

from core.concurrency.bounded_blocking import create_bounded_thread_pool, run_bounded_blocking_call
from core.concurrency.bounded_pool_lifecycle import (
    resolve_lazy_bounded_pool,
    shutdown_lazy_bounded_pool,
)
from core.concurrency.deadlines import MonotonicDeadline, deadline_after
from core.errors.exception_logging import log_exception
from core.errors.exceptions import (
    PayloadTooLargeError,
    ProcessError,
    ServiceUnavailableError,
    SoAIError,
    SoAITimeoutError,
    ValidationError,
)
from core.errors.payload import ErrorPublicPayload
from core.errors.public_projection import apply_public_error_payload
from core.logging.trace import get_logger
from core.math.errors import MathExpressionError
from core.math.expression_limits import (
    MAX_ERROR_DETAIL_CHARS,
    SYMBOLIC_MAX_CONCURRENT_EVALUATIONS,
    SYMBOLIC_MEMORY_LIMIT_BYTES,
)
from core.math.expression_text import normalize_expression_text
from core.math.expression_variables import snapshot_math_variables
from core.math.symbolic_requests import build_symbolic_worker_request
from core.math.symbolic_response_validation import is_valid_symbolic_projection
from core.meta.paths import get_backend_root
from core.serialization.json import serialize_json_compact_stable_strict
from core.serialization.json_parsing import parse_json_dict
from core.system.async_process_capture import run_argv_capture_async
from core.system.resource_limits import PROCESS_MEMORY_SUPERVISION_EXIT_CODE
from core.timing.constants import CONTROL_TIMEOUT_SEC, INTERACTIVE_TIMEOUT_SEC

if TYPE_CHECKING:
    from collections.abc import Callable

    from core.concurrency.bounded_blocking import BoundedBlockingPool
    from core.system.commands import CommandResult
    from core.types.json import JSONDict, JSONValue

__all__ = (
    "SYMBOLIC_MEMORY_EXIT_CODE",
    "SYMBOLIC_MEMORY_MESSAGE",
    "SYMBOLIC_MEMORY_SETUP_EXIT_CODE",
    "SYMBOLIC_WORKER_MODULE",
    "SymbolicMathRunner",
    "read_symbolic_worker_result",
)

LOGGER_NAME = "SoAI.core.math.symbolic_process"
SYMBOLIC_WORKER_MODULE = "core.math.symbolic_worker"
SYMBOLIC_MEMORY_EXIT_CODE = 3
SYMBOLIC_MEMORY_SETUP_EXIT_CODE = 5
SYMBOLIC_MEMORY_MESSAGE = "Symbolic evaluation exceeded the memory limit; simplify the expression or split it into smaller steps"
_OPERATION = "core.math.symbolic_process.evaluate"
_MAX_LOGGED_STDERR_CHARS = 2000


class SymbolicMathRunner:
    def __init__(
        self,
        *,
        timeout_sec: float = CONTROL_TIMEOUT_SEC,
        preparation_pool_factory: Callable[[], BoundedBlockingPool] | None = None,
    ) -> None:
        self._timeout_sec = timeout_sec
        self._admission = asyncio.Semaphore(SYMBOLIC_MAX_CONCURRENT_EVALUATIONS)
        self._preparation_pool: BoundedBlockingPool | None = None
        self._preparation_pool_factory = (
            preparation_pool_factory
            if preparation_pool_factory is not None
            else partial(
                create_bounded_thread_pool,
                label="symbolic_preparation",
                thread_name_prefix="soai-symbolic-preparation",
                max_workers=SYMBOLIC_MAX_CONCURRENT_EVALUATIONS,
                max_in_flight=SYMBOLIC_MAX_CONCURRENT_EVALUATIONS,
            )
        )
        self._closed = False
        self._active = 0

    async def evaluate(self, expression: str, variables: JSONValue | None) -> JSONDict:
        self._require_open()
        snapshot = snapshot_math_variables(variables)
        if not snapshot:
            normalize_expression_text(expression)
        self._preparation_pool = resolve_lazy_bounded_pool(
            self._preparation_pool, self._preparation_pool_factory
        )
        pool = self._preparation_pool
        self._active += 1
        try:
            return await self._evaluate_open(expression, snapshot, pool)
        finally:
            self._active -= 1
            if self._closed and not self._active:
                shutdown_lazy_bounded_pool(pool)

    async def _evaluate_open(
        self, expression: str, variables: JSONDict, pool: BoundedBlockingPool
    ) -> JSONDict:
        prepare = partial(
            build_symbolic_worker_request, expression, variables, timeout_sec=self._timeout_sec
        )
        request = None
        try:
            async with asyncio.timeout(INTERACTIVE_TIMEOUT_SEC):
                if variables:
                    request = await run_bounded_blocking_call(
                        pool, prepare, check_admission=self._require_open
                    )
                    self._require_open()
                await self._admission.acquire()
        except TimeoutError as exception:
            raise _public_error(
                ServiceUnavailableError(
                    "Symbolic evaluation is busy with other calculations; retry shortly."
                )
            ) from exception
        try:
            self._require_open()
            deadline = deadline_after(self._timeout_sec)
            async with asyncio.timeout_at(deadline.deadline_monotonic):
                if request is None:
                    request = await run_bounded_blocking_call(
                        pool, prepare, check_admission=self._require_open
                    )
                self._require_open()
            result = await self._capture(request, pool, deadline)
            async with asyncio.timeout_at(deadline.deadline_monotonic):
                return await run_bounded_blocking_call(
                    pool,
                    partial(read_symbolic_worker_result, result, timeout_sec=self._timeout_sec),
                )
        except TimeoutError as exception:
            raise _execution_timeout(self._timeout_sec) from exception
        finally:
            self._admission.release()

    async def _capture(
        self, request: str, pool: BoundedBlockingPool, deadline: MonotonicDeadline
    ) -> CommandResult:
        executable = sys.executable.strip()
        if not executable:
            raise _public_error(
                ServiceUnavailableError(
                    "Symbolic evaluation is unavailable because the Python interpreter could not be located."
                )
            )
        try:
            return await run_argv_capture_async(
                [executable, "-m", SYMBOLIC_WORKER_MODULE],
                check_acquisition=self._require_open,
                timeout=self._timeout_sec,
                deadline=deadline,
                stdin_text=request,
                cwd=get_backend_root(),
                errors="surrogateescape",
                preparation_pool=pool,
                max_stdout_bytes=SYMBOLIC_MEMORY_LIMIT_BYTES,
                stderr_tail_bytes=4 * (_MAX_LOGGED_STDERR_CHARS + 1),
            )
        except PayloadTooLargeError as exception:
            raise _public_error(
                ProcessError(
                    "Symbolic evaluation output exceeded the memory limit; simplify the expression or split it into smaller steps."
                )
            ) from exception
        except ProcessError as exception:
            failure = _public_error(
                ProcessError(
                    "Symbolic evaluation could not stop normally; retry the calculation",
                    cause=exception,
                )
            )
            log_exception(
                get_logger(LOGGER_NAME),
                failure,
                message="Symbolic evaluation cleanup failed.",
                operation=_OPERATION,
            )
            raise failure from exception

    def shutdown(self) -> None:
        if self._closed:
            return
        self._closed = True
        if not self._active:
            shutdown_lazy_bounded_pool(self._preparation_pool)

    def _require_open(self) -> None:
        if self._closed:
            raise _public_error(
                ServiceUnavailableError(
                    "Symbolic evaluation is unavailable because it is shutting down."
                )
            )


def _execution_timeout(timeout_sec: float) -> SoAITimeoutError:
    return _public_error(
        SoAITimeoutError(
            f"Symbolic evaluation exceeded the {timeout_sec:g}-second limit; simplify the expression or split it into smaller steps."
        )
    )


def read_symbolic_worker_result(result: CommandResult, *, timeout_sec: float) -> JSONDict:
    if result.timed_out:
        raise _execution_timeout(timeout_sec)
    if result.startup_failure is not None:
        raise _public_error(
            ServiceUnavailableError(
                "The calculator worker could not start; check the Python installation and retry."
            )
        )
    if result.return_code == SYMBOLIC_MEMORY_EXIT_CODE:
        raise MathExpressionError(SYMBOLIC_MEMORY_MESSAGE)
    if result.return_code == SYMBOLIC_MEMORY_SETUP_EXIT_CODE:
        raise _worker_failure(
            result,
            reason="could not establish memory supervision",
            public_message=(
                "Symbolic evaluation could not start memory monitoring; check process permissions and retry."
            ),
        )
    if result.return_code == PROCESS_MEMORY_SUPERVISION_EXIT_CODE:
        raise _worker_failure(
            result,
            reason="lost memory supervision",
            public_message="Symbolic evaluation stopped because its memory usage could not be monitored; check process permissions and retry.",
        )
    if result.return_code != 0:
        raise _worker_failure(result, reason="exited with an error")
    try:
        payload = parse_json_dict(
            result.stdout,
            field="symbolic evaluation response",
            reject_duplicate_keys=True,
        )
        serialize_json_compact_stable_strict(payload, ensure_ascii=False).encode("utf-8")
    except (ValidationError, RecursionError, UnicodeEncodeError) as exception:
        raise _worker_failure(result, reason="returned malformed output") from exception
    status = payload.get("status")
    message = payload.get("message")
    if (
        status == "error"
        and isinstance(message, str)
        and len(message) <= MAX_ERROR_DETAIL_CHARS
        and set(payload) == {"status", "message"}
    ):
        raise MathExpressionError(message)
    projection = {key: value for key, value in payload.items() if key != "status"}
    try:
        if status == "ok" and is_valid_symbolic_projection(projection):
            return projection
    except RecursionError as exception:
        raise _worker_failure(result, reason="returned an invalid response") from exception
    raise _worker_failure(result, reason="returned an invalid response")


def _worker_failure(
    result: CommandResult,
    *,
    reason: str,
    public_message: str = "Symbolic evaluation failed unexpectedly; retry the calculation.",
) -> ProcessError:
    error = _public_error(
        ProcessError(
            public_message,
            operation=_OPERATION,
        )
    )
    logger = get_logger(LOGGER_NAME)
    log_exception(
        logger,
        error,
        message=f"Symbolic math worker {reason}.",
        operation=_OPERATION,
        details={"return_code": result.return_code},
    )
    logger.debug("Symbolic math worker stderr: %s", result.stderr[-_MAX_LOGGED_STDERR_CHARS:])
    return error


def _public_error[ErrorT: SoAIError](error: ErrorT) -> ErrorT:
    apply_public_error_payload(
        error,
        ErrorPublicPayload(code=error.code, message=error.message, http_status=error.http_status),
    )
    return error
