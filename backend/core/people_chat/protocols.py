"""SoAI - People storage operations [backend/core/people_chat/protocols.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import Protocol

from core.people_chat.identity import DirectoryCursor, PeopleSession
from core.people_chat.queries import CatalogCursor, MemberRemoval, MemberSettings, MessageWindow
from core.people_chat.uploads import PeopleGrant, UploadContent, UploadIntent
from core.types.json import JSONDict


class DatabasePeopleChatProtocol(Protocol):
    def focus(self, session: PeopleSession, connection_id: str, thread_id: str | None) -> None: ...
    async def visible_notifications(
        self, session: PeopleSession, identities: tuple[str, ...]
    ) -> dict[str, str]: ...
    async def fences(self, session: PeopleSession, thread_id: str | None) -> JSONDict: ...
    async def directory(
        self, session: PeopleSession, prefix: str, cursor: DirectoryCursor | None
    ) -> JSONDict: ...
    async def catalog(
        self, session: PeopleSession, archived: bool, cursor: CatalogCursor | None
    ) -> JSONDict: ...
    async def detail(self, session: PeopleSession, thread_id: str) -> JSONDict: ...
    async def messages(
        self, session: PeopleSession, thread_id: str, window: MessageWindow
    ) -> JSONDict: ...
    async def draft(self, session: PeopleSession, thread_id: str) -> JSONDict: ...
    async def open_thread(self, session: PeopleSession, peer_id: int, boot_id: str) -> str: ...
    async def save_draft(
        self,
        session: PeopleSession,
        thread_id: str,
        boot_id: str,
        revision: int,
        body: str,
        files: tuple[str, ...],
    ) -> int: ...
    async def send(
        self, session: PeopleSession, thread_id: str, boot_id: str, request_id: str, revision: int
    ) -> JSONDict: ...
    async def delete_message(
        self,
        session: PeopleSession,
        thread_id: str,
        boot_id: str,
        message_id: str,
        revision: int,
    ) -> int: ...
    async def mark_read(
        self, session: PeopleSession, thread_id: str, boot_id: str, position: int
    ) -> JSONDict: ...
    async def update_member(
        self,
        session: PeopleSession,
        thread_id: str,
        boot_id: str,
        revision: int,
        settings: MemberSettings | MemberRemoval,
    ) -> int: ...

    async def upload(
        self,
        session: PeopleSession,
        intent: UploadIntent,
        content: UploadContent | None = None,
        attachment_id: str | None = None,
    ) -> JSONDict | None: ...

    async def upload_receipt(
        self, session: PeopleSession, thread_id: str, request_id: str
    ) -> JSONDict: ...

    async def resolve_upload_receipt(
        self, session: PeopleSession, thread_id: str, request_id: str
    ) -> JSONDict: ...

    async def withdraw(
        self,
        session: PeopleSession,
        thread_id: str,
        attachment_id: str,
        boot_id: str,
        revision: int,
    ) -> int: ...

    async def grant(
        self, session: PeopleSession, thread_id: str, attachment_id: str
    ) -> PeopleGrant: ...


__all__ = ("DatabasePeopleChatProtocol",)
