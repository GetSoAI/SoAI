"""SoAI - Validate retained private chat files against a database snapshot [backend/database/people_attachment_validation.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
import sqlite3
from contextlib import ExitStack

from core.concurrency.deadlines import deadline_after
from core.errors.exceptions import PreconditionError, SecurityError, ValidationError
from core.files.content_verification import require_descriptor_content
from core.files.private_storage import people_storage_root
from core.people_chat.content import open_private_attachment
from core.sqlite.connections import connect_existing_sqlite_file
from core.timing.constants import LOCAL_IO_TIMEOUT_SEC
from database.schema_version import (
    ensure_supported_database_schema_version,
    read_database_schema_version,
)


class PeopleBackupMismatch(ValidationError):
    public_message: str | None = (
        "Private chat files do not match the database. Select the matching database and files backup and retry."
    )


def validate_people_files(
    database: str | sqlite3.Connection, managed_root: str, timeout: float
) -> None:
    deadline = deadline_after(timeout)
    root = people_storage_root(managed_root)
    try:
        with ExitStack() as stack:
            if isinstance(database, str):
                connection = connect_existing_sqlite_file(
                    database, read_only=True, timeout=LOCAL_IO_TIMEOUT_SEC
                )
                stack.callback(connection.close)
            else:
                connection = database
            version = read_database_schema_version(connection)
            ensure_supported_database_schema_version(version)
            if version < 5:
                return
            receipts = connection.execute("""
            SELECT upload.storage_key, upload.size_bytes, upload.digest
            FROM people_uploads upload JOIN people_threads thread ON thread.id=upload.thread_id
            WHERE upload.state IN ('ready','claimed')
            AND EXISTS (SELECT 1 FROM webui_users WHERE id IN (thread.first_id,thread.second_id))
            """)
            stack.callback(receipts.close)
            for key, size, digest in receipts:
                descriptor, _ = open_private_attachment(root, key)
                try:
                    require_descriptor_content(
                        descriptor, expected_size=size, expected_sha256=digest, deadline=deadline
                    )
                finally:
                    os.close(descriptor)
    except (OSError, sqlite3.Error, PreconditionError, SecurityError) as exception:
        raise PeopleBackupMismatch(
            "Private attachment verification failed.", cause=exception
        ) from exception


__all__ = ("PeopleBackupMismatch", "validate_people_files")
