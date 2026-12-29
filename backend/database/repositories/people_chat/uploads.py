"""SoAI - Private upload admission, settlement and content grants [backend/database/repositories/people_chat/uploads.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3
import uuid

import aiosqlite

from core.attachments.attachment_constants import STAGED_ATTACHMENT_TTL_MS
from core.errors.exceptions import ConflictError, ValidationError
from core.mutations.identifiers import require_mutation_request_id
from core.mutations.identity_window import validate_mutation_identity_window
from core.people_chat.identity import PeopleSession
from core.people_chat.uploads import PEOPLE_FILE_LIMIT, PeopleGrant, UploadContent, UploadIntent
from core.runtime.boot_id import get_boot_id
from core.timing.epoch import epoch_ms
from core.types.json import JSONDict
from database.core.query_execution import (
    query_one_to_dict,
    sync_fetch_one_as_dict,
    sync_fetch_one_scalar,
)
from database.core.row_materialization import sqlite_row_dict_to_json_dict
from database.core.sqlite_numbers import (
    coerce_required_int_from_sqlite_row,
    coerce_required_nonempty_str_from_sqlite_row,
)
from database.core.sqlite_values import SQLiteRowDict
from database.repositories.event_outbox.library_changes import sync_enqueue_library_changed
from database.repositories.people_chat.access import unavailable
from database.repositories.people_chat.cleanup import ExpiredStaging, expire_staged
from database.repositories.people_chat.drafts import revoke_staged_upload
from database.repositories.people_chat.queries import query_membership
from database.repositories.people_chat.threads import membership, require_runtime

_RECEIPT_SQL = """SELECT thread_id, attachment_id, binding, state, display_name, size_bytes, expires_at_ms
    FROM people_uploads WHERE user_id = ? AND request_id = ?"""


def _receipt(row: SQLiteRowDict, thread_id: str) -> JSONDict:
    if row["thread_id"] != thread_id:
        raise unavailable()
    result = sqlite_row_dict_to_json_dict(row)
    del result["binding"]
    result["boot_id"] = get_boot_id()
    return result


async def query_receipt(
    connection: aiosqlite.Connection, session: PeopleSession, thread_id: str, request_id: str
) -> JSONDict | ExpiredStaging:
    await query_membership(connection, session, thread_id)
    row = await query_one_to_dict(
        connection, _RECEIPT_SQL, (session.user_id, require_mutation_request_id(request_id))
    )
    now = epoch_ms()
    if not row:
        validate_mutation_identity_window(request_id, now)
        raise unavailable()
    if row["state"] == "ready" and coerce_required_int_from_sqlite_row(row, "expires_at_ms") <= now:
        return ExpiredStaging(session.user_id, now)
    return _receipt(row, thread_id)


def resolve_upload_receipt(
    connection: sqlite3.Connection, session: PeopleSession, thread_id: str, request_id: str
) -> JSONDict:
    membership(connection, session, thread_id)
    request_id = require_mutation_request_id(request_id)
    now = epoch_ms()
    expire_staged(connection, session.user_id, now)
    existing = sync_fetch_one_as_dict(
        connection.execute(_RECEIPT_SQL, (session.user_id, request_id))
    )
    if existing is None:
        validate_mutation_identity_window(request_id, now)
        connection.execute(
            """INSERT INTO people_uploads(
                attachment_id,thread_id,user_id,request_id,binding,expires_at_ms,state
            ) VALUES (?,?,?,?,?,?, 'purged')""",
            (uuid.uuid4().hex, thread_id, session.user_id, request_id, "0" * 64, now),
        )
        existing = sync_fetch_one_as_dict(
            connection.execute(_RECEIPT_SQL, (session.user_id, request_id))
        )
    if existing is None:
        raise unavailable()
    return _receipt(existing, thread_id)


def admit_upload(
    connection: sqlite3.Connection,
    session: PeopleSession,
    intent: UploadIntent,
    content: UploadContent | None,
    attachment_id: str | None,
) -> JSONDict | None:
    member = membership(connection, session, intent.thread_id)
    now = epoch_ms()
    expire_staged(connection, session.user_id, now)
    existing = sync_fetch_one_as_dict(
        connection.execute(_RECEIPT_SQL, (session.user_id, intent.request_id))
    )
    if existing:
        if existing["thread_id"] != intent.thread_id or (
            content and existing["binding"] != content.binding
        ):
            raise ConflictError("Upload identity is already in use.")
        return _receipt(existing, intent.thread_id)
    member.require_writable()
    require_runtime(intent.boot_id)
    validate_mutation_identity_window(intent.request_id, now)
    if content and content.size > intent.maximum_bytes:
        raise ValidationError("The file is too large.")
    usage = sync_fetch_one_as_dict(
        connection.execute(
            """SELECT COUNT(*) AS pending, COALESCE(SUM(size_bytes),0) AS used FROM people_uploads
           WHERE user_id=? AND state='ready'""",
            (session.user_id,),
        )
    )
    if (
        not usage
        or coerce_required_int_from_sqlite_row(usage, "pending") >= PEOPLE_FILE_LIMIT * 2
        or coerce_required_int_from_sqlite_row(usage, "used") + (content.size if content else 0)
        > intent.maximum_bytes * PEOPLE_FILE_LIMIT
    ):
        raise ConflictError("Remove staged attachments before adding another file.")
    if not content or attachment_id is None:
        return None
    row = sync_fetch_one_as_dict(
        connection.execute(
            """INSERT INTO people_uploads(
        thread_id,user_id,attachment_id,request_id,binding,display_name,storage_key,size_bytes,digest,expires_at_ms,state
        ) VALUES (?,?,?,?,?,?,?,?,?,?,'ready')
        RETURNING thread_id,attachment_id,binding,state,display_name,size_bytes,expires_at_ms""",
            (
                intent.thread_id,
                session.user_id,
                attachment_id,
                intent.request_id,
                content.binding,
                content.name,
                attachment_id,
                content.size,
                content.digest,
                now + STAGED_ATTACHMENT_TTL_MS,
            ),
        )
    )
    if not row:
        raise unavailable()
    sync_enqueue_library_changed(connection, session.user_id, "PeopleChatChangedEvent")
    return _receipt(row, intent.thread_id)


def withdraw(
    connection: sqlite3.Connection,
    session: PeopleSession,
    thread_id: str,
    attachment_id: str,
    boot_id: str,
    revision: int,
) -> int:
    membership(connection, session, thread_id)
    require_runtime(boot_id)
    keys = (thread_id, session.user_id, attachment_id)
    state = sync_fetch_one_scalar(
        connection.execute(
            "SELECT state FROM people_uploads WHERE thread_id=? AND user_id=? AND attachment_id=? AND position IS NULL",
            keys,
        )
    )
    if state is None:
        raise unavailable()
    draft = sync_fetch_one_scalar(
        connection.execute(
            "SELECT revision FROM people_drafts WHERE thread_id=? AND user_id=?", keys[:2]
        )
    )
    if (draft or 0) != revision:
        raise ConflictError("The saved draft has changed.")
    if connection.execute(
        "DELETE FROM people_draft_files WHERE thread_id=? AND user_id=? AND attachment_id=?", keys
    ).rowcount:
        connection.execute(
            "UPDATE people_drafts SET revision=revision+1 WHERE thread_id=? AND user_id=?", keys[:2]
        )
        revision += 1
    revoke_staged_upload(connection, *keys)
    sync_enqueue_library_changed(connection, session.user_id, "PeopleChatChangedEvent")
    return revision


async def query_grant(
    connection: aiosqlite.Connection, session: PeopleSession, thread_id: str, attachment_id: str
) -> PeopleGrant | ExpiredStaging:
    cutoff = await query_membership(connection, session, thread_id)
    row = await query_one_to_dict(
        connection,
        """SELECT upload.display_name,upload.size_bytes,upload.digest,upload.position,upload.state,upload.expires_at_ms
        FROM people_uploads upload LEFT JOIN people_messages message
        ON message.thread_id=upload.thread_id AND message.position=upload.position AND message.author_id=upload.user_id
        WHERE upload.thread_id=? AND upload.attachment_id=? AND upload.storage_key=upload.attachment_id
          AND ((upload.state='ready' AND upload.user_id=?)
              OR (upload.state='claimed' AND message.position > ? AND message.deleted_at_ms IS NULL))""",
        (thread_id, attachment_id, session.user_id, cutoff),
    )
    if row is None:
        raise unavailable()
    now = epoch_ms()
    if row["state"] == "ready" and coerce_required_int_from_sqlite_row(row, "expires_at_ms") <= now:
        return ExpiredStaging(session.user_id, now)
    return PeopleGrant(
        attachment_id,
        UploadContent(
            coerce_required_nonempty_str_from_sqlite_row(row, "display_name"),
            coerce_required_int_from_sqlite_row(row, "size_bytes"),
            coerce_required_nonempty_str_from_sqlite_row(row, "digest"),
        ),
        get_boot_id(),
        (
            coerce_required_int_from_sqlite_row(row, "position")
            if row["position"] is not None
            else None
        ),
    )


__all__ = ("query_receipt", "resolve_upload_receipt", "admit_upload", "withdraw", "query_grant")
