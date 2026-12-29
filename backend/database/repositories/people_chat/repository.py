"""SoAI - People transaction and snapshot ownership [backend/database/repositories/people_chat/repository.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING

import aiosqlite

from core.errors.exceptions import ConflictError
from core.people_chat.queries import MemberRemoval, MessageWindow
from database.core.read_transaction import run_read_transaction
from database.repositories.people_chat.access import unavailable
from database.repositories.people_chat.cleanup import ExpiredStaging, expire_staged
from database.repositories.people_chat.directory import query_people
from database.repositories.people_chat.messages import delete_message, save_draft, send_message
from database.repositories.people_chat.notifications import PeoplePresence
from database.repositories.people_chat.queries import (
    query_catalog,
    query_draft,
    query_messages,
    query_thread,
)
from database.repositories.people_chat.realtime import viewer_fences
from database.repositories.people_chat.threads import (
    mark_read,
    open_thread,
    update_member,
)
from database.repositories.people_chat.uploads import (
    admit_upload,
    query_grant,
    query_receipt,
    resolve_upload_receipt,
    withdraw,
)
from database.repositories.users.domain_event_outbox_dispatch_signal import (
    notify_domain_event_outbox_dispatch_requested,
)
from database.repositories.users.notification_visibility import visible_people_notifications
from database.repositories.users.notifications_value_validation import (
    read_max_notifications_per_user,
)

if TYPE_CHECKING:
    from core.people_chat.identity import DirectoryCursor, PeopleSession
    from core.people_chat.queries import CatalogCursor, MemberSettings
    from core.people_chat.uploads import PeopleGrant, UploadContent, UploadIntent
    from core.types.json import JSONDict
    from database.repositories.dependencies import DatabaseRepositoryDependencies


class DatabasePeopleChat:
    def __init__(self, deps: DatabaseRepositoryDependencies) -> None:
        self.core = deps.core
        self._deps = deps
        self.presence = PeoplePresence()

    async def _snapshot[Result](
        self, query: Callable[[aiosqlite.Connection], Awaitable[Result | ExpiredStaging]]
    ) -> Result:
        for _ in range(2):
            result = await self.core.reader.execute_read(run_read_transaction, query)
            if not isinstance(result, ExpiredStaging):
                return result
            await self.core.writer.queue_write_operation(
                expire_staged, result.user_id, result.observed
            )
        raise ConflictError("Staged attachments changed during refresh.")

    def focus(self, session: PeopleSession, connection_id: str, thread_id: str | None) -> None:
        self.presence.focus(session, connection_id, thread_id)

    async def visible_notifications(
        self, session: PeopleSession, identities: tuple[str, ...]
    ) -> dict[str, str]:
        async def query(connection: aiosqlite.Connection) -> dict[str, str]:
            return await visible_people_notifications(connection, session, identities)

        return await self.core.reader.execute_read(run_read_transaction, query)

    async def fences(self, session: PeopleSession, thread_id: str | None) -> JSONDict:
        return await self._snapshot(
            lambda connection: viewer_fences(connection, session, thread_id)
        )

    async def directory(
        self, session: PeopleSession, prefix: str, cursor: DirectoryCursor | None
    ) -> JSONDict:
        return await self._snapshot(
            lambda connection: query_people(connection, session, prefix, cursor)
        )

    async def catalog(
        self, session: PeopleSession, archived: bool, cursor: CatalogCursor | None
    ) -> JSONDict:
        return await self._snapshot(
            lambda connection: query_catalog(connection, session, archived, cursor)
        )

    async def detail(self, session: PeopleSession, thread_id: str) -> JSONDict:
        return await self._snapshot(lambda connection: query_thread(connection, session, thread_id))

    async def messages(
        self, session: PeopleSession, thread_id: str, window: MessageWindow
    ) -> JSONDict:
        return await self._snapshot(
            lambda connection: query_messages(connection, session, thread_id, window)
        )

    async def draft(self, session: PeopleSession, thread_id: str) -> JSONDict:
        return await self._snapshot(lambda connection: query_draft(connection, session, thread_id))

    async def open_thread(self, session: PeopleSession, peer_id: int, boot_id: str) -> str:
        return await self.core.writer.queue_write_operation(open_thread, session, peer_id, boot_id)

    async def save_draft(
        self,
        session: PeopleSession,
        thread_id: str,
        boot_id: str,
        revision: int,
        body: str,
        files: tuple[str, ...],
    ) -> int:
        saved = await self.core.writer.queue_write_operation(
            save_draft, session, thread_id, boot_id, revision, body, files
        )
        if saved is None:
            raise unavailable()
        return saved

    async def send(
        self, session: PeopleSession, thread_id: str, boot_id: str, request_id: str, revision: int
    ) -> JSONDict:
        sent = await self.core.writer.queue_write_operation(
            send_message,
            session,
            thread_id,
            boot_id,
            request_id,
            revision,
            self.presence,
            read_max_notifications_per_user(self._deps.config),
            return_committed_result=True,
        )
        if sent is None:
            raise unavailable()
        notify_domain_event_outbox_dispatch_requested(self._deps.event_bus)
        return await self.messages(
            session, thread_id, MessageWindow("receipt", request_id=request_id)
        )

    async def delete_message(
        self,
        session: PeopleSession,
        thread_id: str,
        boot_id: str,
        message_id: str,
        revision: int,
    ) -> int:
        return await self.core.writer.queue_write_operation(
            delete_message, session, thread_id, boot_id, message_id, revision
        )

    async def mark_read(
        self, session: PeopleSession, thread_id: str, boot_id: str, position: int
    ) -> JSONDict:
        return await self.core.writer.queue_write_operation(
            mark_read, session, thread_id, boot_id, position
        )

    async def update_member(
        self,
        session: PeopleSession,
        thread_id: str,
        boot_id: str,
        revision: int,
        settings: MemberSettings | MemberRemoval,
    ) -> int:
        updated = await self.core.writer.queue_write_operation(
            update_member, session, thread_id, boot_id, revision, settings
        )
        if isinstance(settings, MemberRemoval):
            notify_domain_event_outbox_dispatch_requested(self._deps.event_bus)
        return updated

    async def upload(
        self,
        session: PeopleSession,
        intent: UploadIntent,
        content: UploadContent | None = None,
        attachment_id: str | None = None,
    ) -> JSONDict | None:
        return await self.core.writer.queue_write_operation(
            admit_upload,
            session,
            intent,
            content,
            attachment_id,
            retain_resources_until_complete=True,
            return_committed_result=True,
        )

    async def upload_receipt(
        self, session: PeopleSession, thread_id: str, request_id: str
    ) -> JSONDict:
        return await self._snapshot(
            lambda connection: query_receipt(connection, session, thread_id, request_id)
        )

    async def resolve_upload_receipt(
        self, session: PeopleSession, thread_id: str, request_id: str
    ) -> JSONDict:
        return await self.core.writer.queue_write_operation(
            resolve_upload_receipt,
            session,
            thread_id,
            request_id,
            retain_resources_until_complete=True,
            return_committed_result=True,
        )

    async def withdraw(
        self,
        session: PeopleSession,
        thread_id: str,
        attachment_id: str,
        boot_id: str,
        revision: int,
    ) -> int:
        return await self.core.writer.queue_write_operation(
            withdraw, session, thread_id, attachment_id, boot_id, revision
        )

    async def grant(
        self, session: PeopleSession, thread_id: str, attachment_id: str
    ) -> PeopleGrant:
        return await self._snapshot(
            lambda connection: query_grant(connection, session, thread_id, attachment_id),
        )


__all__ = ("DatabasePeopleChat",)
