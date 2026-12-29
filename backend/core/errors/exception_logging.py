"""SoAI - Structured exception logging primitives [backend/core/errors/exception_logging.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING

from core.errors.exceptions import (
    AcceleratorMemoryExhaustedError,
    ApiError,
    ConcurrencyError,
    ConfigurationError,
    ConflictError,
    DatabaseError,
    FeatureDisabledError,
    InsufficientDiskSpaceError,
    NotFoundError,
    PayloadTooLargeError,
    PreconditionError,
    ProcessError,
    ProcessGroupCleanupError,
    SoAIError,
    StateError,
    SystemMemoryExhaustedError,
    ValidationError,
)
from core.errors.trace_logging import TRACE_LEVEL
from core.logging.protocols import LoggerProtocol
from core.openai.openai_sse_error_escalation import OpenAIStreamError
from core.security.public_text_redaction import (
    PUBLIC_DIAGNOSTIC_TEXT_MAX_LENGTH,
    bound_public_text,
    redact_diagnostic_text_fragments,
    sanitize_public_diagnostic_text,
)
from core.security.response_redaction import redact_response_payload

if TYPE_CHECKING:
    from core.logging.protocols import ExcInfoType, LogArg
    from core.types.json import JSONDict, JSONValue

__all__ = (
    "is_operational_failure",
    "log_exception",
    "log_handled_exception",
    "resolve_failure_log_level",
    "resolve_logger_function_by_level",
)


def resolve_logger_function_by_level(
    logger: LoggerProtocol,
    level: str,
) -> Callable[..., None] | None:
    logger_function: Callable[..., None] | None = None
    if level == "trace":

        def _trace_logger_function(
            message: JSONValue,
            *args: LogArg,
            exc_info: ExcInfoType = None,
            stack_info: bool = False,
            stacklevel: int = 1,
            extra: Mapping[str, JSONValue] | None = None,
        ) -> None:
            logger.log(
                TRACE_LEVEL,
                message,
                *args,
                exc_info=exc_info,
                stack_info=stack_info,
                stacklevel=stacklevel,
                extra=extra,
            )

        logger_function = _trace_logger_function
        return logger_function
    try:
        if level == "debug":
            logger_function = logger.debug
        elif level == "info":
            logger_function = logger.info
        elif level == "warning":
            logger_function = logger.warning
        elif level == "error":
            logger_function = logger.error
        elif level == "critical":
            logger_function = logger.critical
    except AttributeError:
        return None
    if callable(logger_function):
        return logger_function
    return None


def _exception_cause(exception: BaseException) -> BaseException | None:
    if isinstance(exception, SoAIError) and exception.cause is not None:
        return exception.cause
    return exception.__cause__


def _build_exception_cause_summary(exception: BaseException) -> str | None:
    visited = {id(exception)}
    summaries: list[str] = []
    cause = _exception_cause(exception)
    while cause is not None and id(cause) not in visited:
        visited.add(id(cause))
        message = sanitize_public_diagnostic_text(str(cause))
        summary = f"{type(cause).__name__}: {message}" if message else type(cause).__name__
        summaries.append(summary)
        cause = _exception_cause(cause)
    if not summaries:
        return None
    return bound_public_text(
        " <- ".join(reversed(summaries)), max_length=PUBLIC_DIAGNOSTIC_TEXT_MAX_LENGTH
    )


def _build_exception_log_payload(
    exception: BaseException,
    *,
    trace_id: str | None,
    operation: str | None,
    details: Mapping[str, JSONValue] | None,
) -> JSONDict:
    if isinstance(exception, SoAIError):
        if trace_id is None:
            trace_id = exception.trace_id
        if operation is None:
            operation = exception.operation
        merged_details = dict(exception.details or {})
        if details is not None:
            merged_details.update(details)
        details = merged_details
    payload: JSONDict = {
        "error_class": type(exception).__name__,
        "error_message": sanitize_public_diagnostic_text(str(exception)) or "",
    }
    cause_summary = _build_exception_cause_summary(exception)
    if cause_summary is not None:
        payload["cause"] = cause_summary
    try:
        notes = exception.__notes__
    except AttributeError:
        notes = []
    if notes:
        payload["error_notes"] = (
            sanitize_public_diagnostic_text(" ".join(notes))
            or "Additional failure diagnostics are available."
        )
    if trace_id:
        payload["trace_id"] = trace_id
    if operation:
        payload["operation"] = redact_diagnostic_text_fragments(operation)
    if details:
        payload["details"] = redact_response_payload(dict(details))
    if isinstance(exception, OpenAIStreamError):
        payload["stream_diagnostic"] = redact_diagnostic_text_fragments(
            exception.diagnostic.render()
        )
    if isinstance(exception, SoAIError):
        payload["code"] = exception.code
        payload["http_status"] = int(exception.http_status)
    return payload


def is_operational_failure(exception: BaseException) -> bool:
    visited: set[int] = set()
    current = exception
    while True:
        if id(current) in visited:
            return False
        visited.add(id(current))
        if isinstance(current, SoAIError):
            if isinstance(current, DatabaseError | StateError | ProcessGroupCleanupError):
                return False
            cause = _exception_cause(current)
            if not (
                current.is_transient
                or current.code == "internal_error"
                and cause is not None
                or isinstance(
                    current,
                    AcceleratorMemoryExhaustedError
                    | ConcurrencyError
                    | ConfigurationError
                    | ConflictError
                    | FeatureDisabledError
                    | InsufficientDiskSpaceError
                    | NotFoundError
                    | PayloadTooLargeError
                    | PreconditionError
                    | ProcessError
                    | SystemMemoryExhaustedError
                    | ValidationError,
                )
                or isinstance(current, ApiError)
                and 400 <= current.http_status < 500
            ):
                return False
        elif isinstance(
            current,
            ConnectionError
            | TimeoutError
            | FileNotFoundError
            | PermissionError
            | FileExistsError
            | IsADirectoryError
            | NotADirectoryError
            | BlockingIOError
            | InterruptedError,
        ):
            cause = _exception_cause(current)
        else:
            return False
        if cause is None:
            return True
        current = cause


def resolve_failure_log_level(exception: BaseException) -> str:
    return "warning" if is_operational_failure(exception) else "error"


def log_exception(
    logger: LoggerProtocol,
    exception: BaseException,
    *,
    message: str,
    trace_id: str | None = None,
    operation: str | None = None,
    details: Mapping[str, JSONValue] | None = None,
    level: str = "error",
) -> None:
    payload = _build_exception_log_payload(
        exception, trace_id=trace_id, operation=operation, details=details
    )
    message = redact_diagnostic_text_fragments(message)
    exception_to_log = exception
    if isinstance(exception, SoAIError):
        cause_exception = exception.cause
        if cause_exception is not None and "error_notes" not in payload:
            exception_to_log = cause_exception
    extra = {"soai_error": payload}
    resolved_exc_info: ExcInfoType = (
        type(exception_to_log),
        exception_to_log,
        exception_to_log.__traceback__,
    )
    logger_function = resolve_logger_function_by_level(logger, level)
    if "error_notes" not in payload and is_operational_failure(exception):
        if callable(logger_function):
            logger_function(message, extra=extra)
        else:
            logger.error(message, extra=extra)
        return
    if callable(logger_function):
        logger_function(message, exc_info=resolved_exc_info, extra=extra)
        return
    logger.error(message, exc_info=resolved_exc_info, extra=extra)


def log_handled_exception(
    logger: LoggerProtocol,
    exception: BaseException,
    *,
    message: str,
    trace_id: str | None = None,
    operation: str | None = None,
    details: Mapping[str, JSONValue] | None = None,
    level: str = "warning",
) -> None:
    payload = _build_exception_log_payload(
        exception, trace_id=trace_id, operation=operation, details=details
    )
    message = redact_diagnostic_text_fragments(message)
    extra = {"soai_error": payload}
    logger_function = resolve_logger_function_by_level(logger, level)
    if callable(logger_function):
        logger_function(message, extra=extra)
        return
    logger.warning(message, extra=extra)
