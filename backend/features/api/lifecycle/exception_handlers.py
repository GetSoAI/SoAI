"""SoAI - Exception handler definitions and registration for FastAPI application [backend/features/api/lifecycle/exception_handlers.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import NoReturn

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException
from starlette.middleware.errors import ServerErrorMiddleware
from starlette.requests import ClientDisconnect
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from core.errors.exception_coercion import coerce_to_soai_error
from core.errors.exception_logging import log_exception
from core.errors.exceptions import ReportedHttpResponseError, SoAIError
from core.logging.trace import get_logger
from core.runtime.soai_identifiers import create_request_id
from core.system_api.request_paths import (
    get_scope_path,
    is_anthropic_api_request_path,
    is_openai_compatibility_request_path,
)
from features.api.lifecycle.rate_limiting_config import (
    handle_rate_limit_exceeded,
)
from features.api.middleware.openai_response_metadata import (
    apply_anthropic_response_metadata_headers,
    apply_openai_response_metadata_headers,
    initialize_openai_response_metadata,
)
from features.api.rate_limiting.rate_limit_evaluator import ApiRateLimitExceeded
from features.api.runtime.boundary_error_responses import (
    build_boundary_error_json_response_for_request,
    build_boundary_error_json_response_for_soai_error,
    build_boundary_http_exception_json_response,
    build_boundary_request_validation_json_response,
    build_coerced_json_error_response,
)
from features.api.runtime.context import get_request_trace_id

__all__ = (
    "HttpExceptionBoundary",
    "handle_http_exception",
    "handle_request_validation_error",
    "handle_soai_error",
    "register_exception_handlers",
)

LOGGER_NAME = "SoAI.features.api.exception_handlers"
OPERATION = "api_lifecycle.unhandled_exception"


async def handle_soai_error(request: Request, exception: Exception) -> JSONResponse:
    trace_id = get_request_trace_id(request)
    coerced = (
        exception
        if isinstance(exception, SoAIError)
        else coerce_to_soai_error(exception, trace_id=trace_id)
    )
    return build_boundary_error_json_response_for_soai_error(
        request,
        coerced,
        trace_id=trace_id,
    )


async def handle_http_exception(request: Request, exception: Exception) -> JSONResponse:
    trace_id = get_request_trace_id(request)
    if not isinstance(exception, HTTPException):
        return build_coerced_json_error_response(
            exception,
            trace_id=trace_id,
            operation="api_lifecycle.http_exception",
        )
    return build_boundary_http_exception_json_response(
        request,
        exception,
        trace_id=trace_id,
    )


async def handle_request_validation_error(request: Request, exception: Exception) -> JSONResponse:
    trace_id = get_request_trace_id(request)
    return build_boundary_request_validation_json_response(
        request,
        exception,
        trace_id=trace_id,
    )


def _build_unhandled_response(request: Request, path: str, trace_id: str) -> JSONResponse:
    response = build_boundary_error_json_response_for_request(
        request,
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        message="Internal server error.",
        soai_code="server_error",
        trace_id=trace_id,
    )
    if is_anthropic_api_request_path(path):
        apply_anthropic_response_metadata_headers(request.scope, response.headers)
    elif is_openai_compatibility_request_path(path):
        apply_openai_response_metadata_headers(request.scope, response.headers)
    return response


class HttpExceptionBoundary:
    def __init__(self, app: ASGIApp) -> None:
        self.app = ServerErrorMiddleware(app, handler=_raise_http_response_failure)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        response_started = False
        response_completed = False

        async def track_response(message: Message) -> None:
            nonlocal response_started, response_completed
            message_type = message["type"]
            if message_type == "http.response.start":
                response_started = True
            await send(message)
            if message_type == "http.response.body" and not message.get("more_body", False):
                response_completed = True

        try:
            await self.app(scope, receive, track_response)
        except ReportedHttpResponseError as failure:
            exception = failure.__cause__ or failure
            if isinstance(exception, ClientDisconnect):
                return
            request = Request(scope)
            path = get_scope_path(scope)
            trace_id = get_request_trace_id(request)
            if trace_id is None:
                trace_id = (
                    initialize_openai_response_metadata(scope).fallback_request_id
                    if is_openai_compatibility_request_path(path)
                    else create_request_id(prefix="http")
                )
            error = coerce_to_soai_error(exception)
            log_exception(
                get_logger(LOGGER_NAME),
                error,
                message="Unhandled exception in API handler.",
                trace_id=trace_id,
                operation=OPERATION,
            )
            if response_completed:
                return
            if response_started:
                raise
            await _build_unhandled_response(request, path, trace_id)(scope, receive, send)


async def _raise_http_response_failure(_request: Request, exception: Exception) -> NoReturn:
    raise ReportedHttpResponseError("HTTP response could not be completed.") from exception


def register_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(SoAIError, handle_soai_error)
    app.add_exception_handler(HTTPException, handle_http_exception)
    app.add_exception_handler(RequestValidationError, handle_request_validation_error)
    app.add_exception_handler(ApiRateLimitExceeded, handle_rate_limit_exceeded)
