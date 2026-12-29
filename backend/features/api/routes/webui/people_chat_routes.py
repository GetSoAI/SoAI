"""SoAI - People WebUI endpoints [backend/features/api/routes/webui/people_chat_routes.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from typing import Annotated, Literal

import pydantic
from fastapi import Depends, Request
from starlette.responses import JSONResponse, Response

from core.errors.exceptions import ValidationError
from core.mutations.identifiers import require_mutation_request_id
from core.people_chat.identity import DirectoryCursor
from core.people_chat.queries import CatalogCursor, MemberRemoval, MemberSettings, MessageWindow
from core.state.access import AccessAction
from core.timing.constants import LONG_REQUEST_TIMEOUT_SEC
from core.types.json import JSONDict
from features.api.middleware.acl_enforcement import require_actions
from features.api.routes.webui.people_chat_access import PeopleRequest, people_request
from features.api.routes.webui.people_chat_files import attachment_response, upload_attachment
from features.api.runtime.container.api_routers import ApiRouters
from features.api.runtime.context import ApiContext, resolve_api_context
from features.api.runtime.request_payloads import read_bounded_json_dict_payload_or_raise
from features.api.schemas.people_chat import (
    PeopleMutation,
    ReadThread,
    RemoveThread,
    RevisionMutation,
    SaveDraft,
    SendMessage,
    UpdateMember,
)


async def _payload[Payload: PeopleMutation](request: Request, schema: type[Payload]) -> Payload:
    invalid = "Invalid People request."
    payload = await read_bounded_json_dict_payload_or_raise(
        request,
        max_body_bytes=524288,
        invalid_json_message=invalid,
        invalid_object_message=invalid,
        payload_too_large_message="People request too large.",
        normalization_error_message=invalid,
        strict_utf8=True,
        reject_duplicate_keys=True,
    )
    try:
        return schema.model_validate(payload)
    except pydantic.ValidationError as exception:
        raise ValidationError(invalid) from exception


def _response(data: JSONDict) -> JSONResponse:
    return JSONResponse(data, headers={"Cache-Control": "private, no-store"})


async def _directory(
    people: Annotated[PeopleRequest, Depends(people_request)],
    prefix: str = "",
    after: str | None = None,
    viewer_id: int | None = None,
    boot_id: str | None = None,
    revision: int | None = None,
    original_prefix: str | None = None,
) -> JSONResponse:
    cursor = None
    if any(value is not None for value in (after, viewer_id, boot_id, revision, original_prefix)):
        if (
            after is None
            or viewer_id is None
            or boot_id is None
            or revision is None
            or original_prefix is None
        ):
            raise ValidationError("Incomplete directory cursor.")
        cursor = DirectoryCursor(viewer_id, boot_id, revision, original_prefix, after)
    return _response(await people.database.directory(people.session, prefix, cursor))


async def _catalog(
    people: Annotated[PeopleRequest, Depends(people_request)],
    archived: bool = False,
    before: int | None = None,
    viewer_id: int | None = None,
    boot_id: str | None = None,
    revision: int | None = None,
    directory_revision: int | None = None,
    original_archived: bool | None = None,
) -> JSONResponse:
    cursor = None
    if any(
        value is not None
        for value in (before, viewer_id, boot_id, revision, directory_revision, original_archived)
    ):
        if before is None or viewer_id is None or boot_id is None or revision is None:
            raise ValidationError("Incomplete conversation cursor.")
        if directory_revision is None or original_archived is None:
            raise ValidationError("Incomplete conversation cursor.")
        cursor = CatalogCursor(
            viewer_id, boot_id, original_archived, directory_revision, revision, before
        )
    return _response(await people.database.catalog(people.session, archived, cursor))


async def _open(
    request: Request, user_id: int, people: Annotated[PeopleRequest, Depends(people_request)]
) -> JSONResponse:
    payload = await _payload(request, PeopleMutation)
    thread_id = await people.database.open_thread(people.session, user_id, payload.boot_id)
    return _response({"thread_id": thread_id, "boot_id": payload.boot_id})


async def _thread(
    thread_id: str, people: Annotated[PeopleRequest, Depends(people_request)]
) -> JSONResponse:
    return _response(await people.database.detail(people.session, thread_id))


async def _messages(
    thread_id: str,
    people: Annotated[PeopleRequest, Depends(people_request)],
    mode: Literal["tail", "before", "after", "around", "changes"] = "tail",
    anchor: int = 0,
    upper: int | None = None,
) -> JSONResponse:
    return _response(
        await people.database.messages(
            people.session, thread_id, MessageWindow(mode, anchor, upper)
        )
    )


async def _receipt(
    thread_id: str, request_id: str, people: Annotated[PeopleRequest, Depends(people_request)]
) -> JSONResponse:
    window = MessageWindow("receipt", request_id=require_mutation_request_id(request_id))
    return _response(await people.database.messages(people.session, thread_id, window))


async def _draft(
    thread_id: str, people: Annotated[PeopleRequest, Depends(people_request)]
) -> JSONResponse:
    return _response(await people.database.draft(people.session, thread_id))


async def _save(
    request: Request, thread_id: str, people: Annotated[PeopleRequest, Depends(people_request)]
) -> JSONResponse:
    payload = await _payload(request, SaveDraft)
    revision = await people.database.save_draft(
        people.session,
        thread_id,
        payload.boot_id,
        payload.revision,
        payload.body,
        tuple(payload.files),
    )
    return _response({"revision": revision})


async def _send(
    request: Request, thread_id: str, people: Annotated[PeopleRequest, Depends(people_request)]
) -> JSONResponse:
    payload = await _payload(request, SendMessage)
    async with asyncio.timeout(LONG_REQUEST_TIMEOUT_SEC):
        return _response(
            await people.database.send(
                people.session,
                thread_id,
                payload.boot_id,
                payload.request_id,
                payload.draft_revision,
            )
        )


async def _delete(
    request: Request,
    thread_id: str,
    message_id: str,
    people: Annotated[PeopleRequest, Depends(people_request)],
) -> JSONResponse:
    payload = await _payload(request, RevisionMutation)
    revision = await people.database.delete_message(
        people.session,
        thread_id,
        payload.boot_id,
        message_id,
        payload.revision,
    )
    return _response({"revision": revision})


async def _read(
    request: Request, thread_id: str, people: Annotated[PeopleRequest, Depends(people_request)]
) -> JSONResponse:
    payload = await _payload(request, ReadThread)
    return _response(
        await people.database.mark_read(
            people.session, thread_id, payload.boot_id, payload.position
        )
    )


async def _update_member(
    request: Request, thread_id: str, people: Annotated[PeopleRequest, Depends(people_request)]
) -> JSONResponse:
    payload = await _payload(request, UpdateMember)
    revision = await people.database.update_member(
        people.session,
        thread_id,
        payload.boot_id,
        payload.revision,
        MemberSettings(payload.archived, payload.title, payload.color, payload.favorite),
    )
    return _response({"revision": revision})


async def _remove_thread(
    request: Request, thread_id: str, people: Annotated[PeopleRequest, Depends(people_request)]
) -> JSONResponse:
    payload = await _payload(request, RemoveThread)
    revision = await people.database.update_member(
        people.session,
        thread_id,
        payload.boot_id,
        payload.revision,
        MemberRemoval(payload.draft_revision, tuple(payload.staged_ids)),
    )
    return _response({"revision": revision})


async def _upload(
    request: Request,
    thread_id: str,
    request_id: str,
    boot_id: str,
    people: Annotated[PeopleRequest, Depends(people_request)],
    context: ApiContext = Depends(resolve_api_context),
) -> JSONResponse:
    return _response(
        await upload_attachment(request, context, people.session, thread_id, request_id, boot_id)
    )


async def _upload_receipt(
    request: Request,
    thread_id: str,
    request_id: str,
    people: Annotated[PeopleRequest, Depends(people_request)],
) -> JSONResponse:
    receipt_operation = people.database.upload_receipt
    if request.method == "POST":
        receipt_operation = people.database.resolve_upload_receipt
    return _response(await receipt_operation(people.session, thread_id, request_id))


async def _withdraw(
    request: Request,
    thread_id: str,
    attachment_id: str,
    people: Annotated[PeopleRequest, Depends(people_request)],
) -> JSONResponse:
    payload = await _payload(request, RevisionMutation)
    revision = await people.database.withdraw(
        people.session, thread_id, attachment_id, payload.boot_id, payload.revision
    )
    return _response({"revision": revision})


async def _content(
    request: Request,
    thread_id: str,
    attachment_id: str,
    people: Annotated[PeopleRequest, Depends(people_request)],
    thumbnail: bool = False,
    preview: bool = False,
    context: ApiContext = Depends(resolve_api_context),
) -> Response:
    return await attachment_response(
        request, context, people.session, thread_id, attachment_id, thumbnail, preview
    )


def register_routes(routers: ApiRouters) -> None:
    access = [Depends(require_actions(AccessAction.AUTH_COOKIE, AccessAction.PEOPLE_CHAT))]
    routers.webui.get("/people-chat/people", dependencies=access)(_directory)
    routers.webui.get("/people-chat/threads", dependencies=access)(_catalog)
    routers.webui.put("/people-chat/threads/by-peer/{user_id}", dependencies=access)(_open)
    routers.webui.get("/people-chat/threads/{thread_id}", dependencies=access)(_thread)
    routers.webui.get("/people-chat/threads/{thread_id}/messages", dependencies=access)(_messages)
    routers.webui.get(
        "/people-chat/threads/{thread_id}/receipts/{request_id}", dependencies=access
    )(_receipt)
    routers.webui.get("/people-chat/threads/{thread_id}/draft", dependencies=access)(_draft)
    routers.webui.put("/people-chat/threads/{thread_id}/draft", dependencies=access)(_save)
    routers.webui.post("/people-chat/threads/{thread_id}/messages", dependencies=access)(_send)
    routers.webui.delete(
        "/people-chat/threads/{thread_id}/messages/{message_id}", dependencies=access
    )(_delete)
    routers.webui.put("/people-chat/threads/{thread_id}/read", dependencies=access)(_read)
    routers.webui.put("/people-chat/threads/{thread_id}/settings", dependencies=access)(
        _update_member
    )
    routers.webui.delete("/people-chat/threads/{thread_id}", dependencies=access)(_remove_thread)
    uploads = "/people-chat/threads/{thread_id}/uploads/{request_id}"
    attachments = "/people-chat/threads/{thread_id}/attachments/{attachment_id}"
    routers.webui.put(uploads, dependencies=access)(_upload)
    routers.webui.get(uploads, dependencies=access)(_upload_receipt)
    routers.webui.post(uploads, dependencies=access)(_upload_receipt)
    routers.webui.delete(attachments, dependencies=access)(_withdraw)
    routers.webui.get(attachments, dependencies=access)(_content)
    routers.webui.head(attachments, dependencies=access)(_content)


__all__ = ("register_routes",)
