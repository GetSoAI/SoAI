"""SoAI - Authenticated Studio task and artifact routes [backend/features/api/routes/studio.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from fastapi import Depends, Query, Request
from starlette.responses import Response

from core.config.byte_sizes import mib_to_bytes
from core.files.export import build_content_disposition_inline
from core.ipc.settings import resolve_ipc_max_message_bytes
from core.state.access import AccessAction
from core.studio.account_access import (
    STUDIO_ARTIFACT_ACTIONS,
    STUDIO_DELETION_ACTIONS,
    STUDIO_READ_ACTIONS,
    STUDIO_RENAME_ACTIONS,
    STUDIO_SUBMISSION_ACTIONS,
)
from core.studio.creation_batch import STUDIO_CREATION_BATCH_BODY_LIMIT_BYTES
from core.studio.history_filters import StudioHistoryFilters
from core.studio.submission import read_studio_submission_identity
from core.timing.constants import LOCAL_IO_TIMEOUT_SEC
from core.types.json import JSONDict
from core.validation.javascript_integer import JAVASCRIPT_SAFE_INTEGER_MAX
from features.api.middleware.acl_enforcement import require_actions
from features.api.runtime.container.api_routers import ApiRouters
from features.api.runtime.context import (
    ApiContext,
    require_request_context_instance,
    resolve_api_context,
)
from features.api.runtime.current_user import CurrentUser, get_current_user
from features.api.runtime.request_payloads import read_bounded_json_dict_payload_or_raise
from features.api.runtime.response_body import create_json_body_response

__all__ = ("register_routes",)


def register_routes(routers: ApiRouters) -> None:
    read_dependencies = (Depends(require_actions(AccessAction.AUTH_COOKIE, *STUDIO_READ_ACTIONS)),)
    submit_dependencies = (
        Depends(require_actions(AccessAction.AUTH_COOKIE, *STUDIO_SUBMISSION_ACTIONS)),
    )
    rename_dependencies = (
        Depends(require_actions(AccessAction.AUTH_COOKIE, *STUDIO_RENAME_ACTIONS)),
    )
    artifact_dependencies = (
        Depends(require_actions(AccessAction.AUTH_COOKIE, *STUDIO_ARTIFACT_ACTIONS)),
    )

    @routers.studio.get("/context", dependencies=read_dependencies)
    async def context(
        api_context: ApiContext = Depends(resolve_api_context),
        _user: CurrentUser = Depends(get_current_user),
    ) -> Response:
        return create_json_body_response(
            content=await api_context.dependencies.studio_submission.context(), no_store=True
        )

    @routers.studio.post("/tasks", dependencies=submit_dependencies)
    async def submit(
        request: Request,
        api_context: ApiContext = Depends(resolve_api_context),
        _user: CurrentUser = Depends(get_current_user),
    ) -> Response:
        envelope = await _read_studio_payload(
            request,
            max_body_bytes=min(
                mib_to_bytes(2),
                resolve_ipc_max_message_bytes(api_context.dependencies.config),
            ),
            label="Studio request",
        )
        request_id, runtime_id = read_studio_submission_identity(envelope)
        receipt = await api_context.dependencies.studio_submission.submit(
            request_id=request_id,
            runtime_id=runtime_id,
            request=envelope,
            context=require_request_context_instance(request),
        )
        return create_json_body_response(
            content={"status": "accepted", "task_id": receipt.task_id},
            status_code=202 if receipt.created else 200,
            no_store=True,
        )

    @routers.studio.get("/tasks", dependencies=read_dependencies)
    async def history(
        limit: int = Query(20, ge=1, le=50),
        cursor: str | None = Query(None, max_length=4096),
        query: str | None = Query(None, alias="q", max_length=256),
        hide_upscaled_originals: bool = Query(False),
        operation: str | None = Query(None, max_length=32),
        status: str | None = Query(None, max_length=32),
        source: str | None = Query(None, max_length=32),
        api_context: ApiContext = Depends(resolve_api_context),
        user: CurrentUser = Depends(get_current_user),
    ) -> Response:
        content = await api_context.dependencies.database_studio_catalog.list_owned_studio(
            user["id"],
            limit=limit,
            cursor=cursor,
            query=query,
            hide_upscaled_originals=hide_upscaled_originals,
            filters=StudioHistoryFilters(operation, status, source),
        )
        return create_json_body_response(content=content, no_store=True)

    @routers.studio.post(
        "/tasks/batch-delete",
        dependencies=(
            Depends(require_actions(AccessAction.AUTH_COOKIE, *STUDIO_DELETION_ACTIONS)),
        ),
    )
    async def batch_delete(
        request: Request,
        api_context: ApiContext = Depends(resolve_api_context),
        user: CurrentUser = Depends(get_current_user),
    ) -> Response:
        payload = await _read_studio_payload(
            request,
            max_body_bytes=STUDIO_CREATION_BATCH_BODY_LIMIT_BYTES,
            label="Studio deletion request",
        )
        receipt = await api_context.dependencies.studio_deletion.request(user["id"], payload)
        return create_json_body_response(
            content=receipt.content, status_code=202 if receipt.created else 200, no_store=True
        )

    @routers.studio.get("/tasks/batch-delete/{request_id}", dependencies=rename_dependencies)
    async def batch_delete_status(
        request_id: str,
        api_context: ApiContext = Depends(resolve_api_context),
        user: CurrentUser = Depends(get_current_user),
    ) -> Response:
        content = await api_context.dependencies.studio_deletion.status(user["id"], request_id)
        return create_json_body_response(content=content, no_store=True)

    @routers.studio.patch("/tasks/batch-edit", dependencies=rename_dependencies)
    async def batch_edit(
        request: Request,
        api_context: ApiContext = Depends(resolve_api_context),
        user: CurrentUser = Depends(get_current_user),
    ) -> Response:
        payload = await _read_studio_payload(
            request,
            max_body_bytes=STUDIO_CREATION_BATCH_BODY_LIMIT_BYTES,
            label="Studio title edit request",
        )
        content = await api_context.dependencies.database_studio_catalog.edit_owned_studio_titles(
            user["id"], payload
        )
        return create_json_body_response(content=content, no_store=True)

    @routers.studio.patch("/tasks/{task_id}/title", dependencies=rename_dependencies)
    async def rename(
        task_id: str,
        request: Request,
        api_context: ApiContext = Depends(resolve_api_context),
        user: CurrentUser = Depends(get_current_user),
    ) -> Response:
        payload = await _read_studio_payload(
            request, max_body_bytes=2048, label="generation title request"
        )
        content = await api_context.dependencies.database_studio_catalog.rename_owned_studio(
            user["id"], task_id, payload.get("title"), payload.get("expected_title_revision")
        )
        return create_json_body_response(content=content, no_store=True)

    @routers.studio.get("/tasks/{task_id}", dependencies=read_dependencies)
    async def detail(
        task_id: str,
        request: Request,
        verify: bool = Query(False),
        api_context: ApiContext = Depends(resolve_api_context),
        user: CurrentUser = Depends(get_current_user),
    ) -> Response:
        content = (
            await api_context.dependencies.studio_artifacts.verify(
                task_id, context=require_request_context_instance(request)
            )
            if verify
            else await api_context.dependencies.database_studio_catalog.read_owned_studio(
                user["id"], task_id
            )
        )
        if (
            content.get("status") == "processing"
            and content.get("cancellation_requested_at_ms") is None
        ):
            progress = await api_context.dependencies.read_studio_inference_progress(
                user["id"], task_id
            )
            if progress is not None:
                content["studio_inference_progress"] = progress
        return create_json_body_response(content=content, no_store=True)

    @routers.studio.get("/tasks/{task_id}/outputs", dependencies=read_dependencies)
    async def outputs(
        task_id: str,
        request: Request,
        after_index: int | None = Query(None, ge=0, lt=JAVASCRIPT_SAFE_INTEGER_MAX),
        limit: int = Query(20, ge=1, le=50),
        verify: bool = Query(False),
        api_context: ApiContext = Depends(resolve_api_context),
        user: CurrentUser = Depends(get_current_user),
    ) -> Response:
        content = (
            await api_context.dependencies.studio_artifacts.verify_outputs(
                task_id,
                context=require_request_context_instance(request),
                after_index=after_index,
                limit=limit,
            )
            if verify
            else await api_context.dependencies.database_studio_artifact_records.read_owned_studio_outputs(
                user["id"],
                task_id,
                after_index=after_index,
                limit=limit,
            )
        )
        return create_json_body_response(content=content, no_store=True)

    @routers.studio.get(
        "/tasks/{task_id}/outputs/{index}",
        dependencies=artifact_dependencies,
    )
    async def output(
        task_id: str,
        index: int,
        request: Request,
        api_context: ApiContext = Depends(resolve_api_context),
        _user: CurrentUser = Depends(get_current_user),
    ) -> Response:
        snapshot = await api_context.dependencies.studio_artifacts.read(
            task_id,
            index,
            context=require_request_context_instance(request),
            timeout=LOCAL_IO_TIMEOUT_SEC,
        )
        return Response(
            snapshot.image_bytes,
            media_type=snapshot.content_type,
            headers={
                "Cache-Control": "private, no-store",
                "Content-Disposition": build_content_disposition_inline(snapshot.download_filename),
                "X-Content-Type-Options": "nosniff",
            },
        )

    @routers.studio.get(
        "/tasks/{task_id}/outputs/{index}/original",
        dependencies=artifact_dependencies,
    )
    async def original(
        task_id: str,
        index: int,
        request: Request,
        api_context: ApiContext = Depends(resolve_api_context),
        _user: CurrentUser = Depends(get_current_user),
    ) -> Response:
        content, content_type = await api_context.dependencies.studio_artifacts.read_original(
            task_id,
            index,
            context=require_request_context_instance(request),
            timeout=LOCAL_IO_TIMEOUT_SEC,
        )
        return Response(
            content,
            media_type=content_type,
            headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
        )


async def _read_studio_payload(request: Request, *, max_body_bytes: int, label: str) -> JSONDict:
    return await read_bounded_json_dict_payload_or_raise(
        request,
        max_body_bytes=max_body_bytes,
        invalid_json_message="Studio requires valid UTF-8 JSON with unique keys.",
        invalid_object_message="Studio requires a JSON object.",
        payload_too_large_message=f"The {label} exceeds its byte limit.",
        normalization_error_message=f"The {label} could not be decoded.",
        strict_utf8=True,
        reject_duplicate_keys=True,
    )
