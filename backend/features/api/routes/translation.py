"""SoAI - Authenticated shared text translation API [backend/features/api/routes/translation.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from fastapi import Depends, Request
from starlette.responses import JSONResponse

from core.errors.error_types import ErrorType
from core.errors.exceptions import NotFoundError, ValidationError
from core.errors.public_projection import project_specific_public_exception
from core.runtime.request_trace_id import get_request_trace_id
from core.state.access import AccessAction
from core.translation.admission import TranslationOperationRequest
from core.translation.contracts import MAX_REQUEST_BYTES
from core.translation.workspace import (
    TranslationWorkspaceClaim,
    TranslationWorkspaceDraft,
    decode_workspace_revision,
)
from core.types.json import JSONDict
from core.types.json_value import require_json_dict
from core.validation.strict_numbers import require_positive_int_strict
from features.api.runtime.access_dependencies import require_action_dependencies
from features.api.runtime.auth_request_state import require_request_auth_method
from features.api.runtime.container.api_routers import ApiRouters
from features.api.runtime.context import (
    ApiContext,
    require_request_context_instance,
    resolve_api_context,
)
from features.api.runtime.current_user import CurrentUser, get_current_user
from features.api.runtime.errors import (
    raise_forbidden,
    raise_invalid_request,
    raise_not_found,
    raise_public_error,
    raise_unauthorized,
)
from features.api.runtime.request_payloads import read_bounded_json_dict_payload_or_raise
from features.api.runtime.response_body import create_json_body_response

__all__ = ("register_routes",)


def _require_translation_session(request: Request) -> None:
    if require_request_auth_method(request) != "jwt_cookie":
        raise_unauthorized(request, "Sign in with a browser session to use text translation.")


def register_routes(routers: ApiRouters) -> None:
    dependencies = (
        *require_action_dependencies(
            AccessAction.AUTH_COOKIE,
            AccessAction.OPENAI_API,
            AccessAction.MODEL_READ,
            AccessAction.TASK_MANAGEMENT,
        ),
        Depends(_require_translation_session),
    )

    @routers.translation.get("/context", dependencies=dependencies)
    async def translation_context(
        api_context: ApiContext = Depends(resolve_api_context),
        _user: CurrentUser = Depends(get_current_user),
    ) -> JSONResponse:
        context = await api_context.dependencies.orchestrator_control.translation_context()
        return create_json_body_response(content=context, no_store=True)

    @routers.translation.post("/tasks", dependencies=dependencies)
    async def submit_translation(
        request: Request,
        api_context: ApiContext = Depends(resolve_api_context),
        user: CurrentUser = Depends(get_current_user),
    ) -> JSONResponse:
        envelope = await _read_translation_body(request)
        return await _submit(request, api_context, user, envelope)

    @routers.translation.get("/workspace", dependencies=dependencies)
    async def read_workspace(
        api_context: ApiContext = Depends(resolve_api_context),
        user: CurrentUser = Depends(get_current_user),
    ) -> JSONResponse:
        workspace = await api_context.dependencies.database_tasks.read_translation_workspace(
            user["id"]
        )
        return create_json_body_response(content=workspace, no_store=True)

    @routers.translation.put("/workspace", dependencies=dependencies)
    async def save_workspace(
        request: Request,
        api_context: ApiContext = Depends(resolve_api_context),
        user: CurrentUser = Depends(get_current_user),
    ) -> JSONResponse:
        envelope = await _read_translation_body(request)
        revision, draft = _workspace_request(request, envelope, user, set())
        workspace = await api_context.dependencies.database_tasks.save_translation_workspace(
            user["id"], revision, draft
        )
        return create_json_body_response(content=workspace, no_store=True)

    @routers.translation.post("/workspace/tasks", dependencies=dependencies)
    async def submit_workspace(
        request: Request,
        api_context: ApiContext = Depends(resolve_api_context),
        user: CurrentUser = Depends(get_current_user),
    ) -> JSONResponse:
        envelope = await _read_translation_body(request)
        revision, draft = _workspace_request(request, envelope, user, {"request_id", "runtime_id"})
        if revision is None:
            raise_invalid_request(request, "Save the translation workspace before submitting.")
        try:
            translation = draft.translation_request()
        except ValidationError as exception:
            raise_invalid_request(request, str(exception), error_type="translation_invalid_request")
        submission = {
            "request_id": envelope["request_id"],
            "runtime_id": envelope["runtime_id"],
            "request": translation,
        }
        return await _submit(
            request, api_context, user, submission, TranslationWorkspaceClaim(revision, draft)
        )

    @routers.translation.get("/tasks/{task_id}", dependencies=dependencies)
    async def owned_translation(
        task_id: str,
        request: Request,
        api_context: ApiContext = Depends(resolve_api_context),
        user: CurrentUser = Depends(get_current_user),
    ) -> JSONResponse:
        try:
            result = await api_context.dependencies.database_tasks.read_owned_translation(
                user["id"], task_id
            )
        except NotFoundError:
            raise_not_found(
                request, "This translation is unavailable. Submit a new request if needed."
            )
        return create_json_body_response(content=result, no_store=True)


async def _read_translation_body(request: Request) -> JSONDict:
    return await read_bounded_json_dict_payload_or_raise(
        request,
        max_body_bytes=MAX_REQUEST_BYTES,
        invalid_json_message="Translation requires valid UTF-8 JSON with unique keys.",
        invalid_object_message="Translation admission requires a JSON object.",
        payload_too_large_message="The translation request exceeds its byte limit.",
        normalization_error_message="The translation request could not be decoded.",
        strict_utf8=True,
        reject_duplicate_keys=True,
    )


def _workspace_request(
    request: Request, envelope: JSONDict, user: CurrentUser, additional_keys: set[str]
) -> tuple[str | None, TranslationWorkspaceDraft]:
    try:
        if set(envelope) != {"intended_user_id", "expected_revision", "draft"} | additional_keys:
            raise ValidationError("The translation workspace request has unsupported fields.")
        intended_user_id = require_positive_int_strict(
            envelope["intended_user_id"], error_message="The intended account is invalid."
        )
        if intended_user_id != user["id"]:
            raise_forbidden(request, "The translation workspace belongs to a different account.")
        return (
            decode_workspace_revision(envelope["expected_revision"]),
            TranslationWorkspaceDraft.decode(
                require_json_dict(envelope["draft"], label="Workspace draft")
            ),
        )
    except ValidationError as exception:
        raise_invalid_request(request, str(exception), error_type="translation_invalid_request")


async def _submit(
    request: Request,
    api_context: ApiContext,
    user: CurrentUser,
    envelope: JSONDict,
    workspace: TranslationWorkspaceClaim | None = None,
) -> JSONResponse:
    try:
        operation = TranslationOperationRequest.from_envelope(
            envelope,
            user_id=user["id"],
            request_context=require_request_context_instance(request),
            workspace=workspace,
        )
        receipt = await api_context.dependencies.orchestrator_control.accept_translation(operation)
    except ValidationError as exception:
        public_error = project_specific_public_exception(
            exception, trace_id=get_request_trace_id(request)
        )
        if public_error is not None and public_error.code == "translation_invalid_request":
            raise_public_error(public_error, error_type=ErrorType.INVALID_REQUEST)
        raise_invalid_request(request, str(exception), error_type="translation_invalid_request")
    return create_json_body_response(
        content={"task_id": receipt.task_id},
        status_code=202 if receipt.created else 200,
        no_store=True,
    )
