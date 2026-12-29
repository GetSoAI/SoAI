"""SoAI - Private two-party conversation storage [backend/database/schema_scripts/people_chat.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3

from core.conversations.conversation_draft_content_validation import CHAT_COMPOSER_TEXT_MAX_LENGTH
from core.validation.javascript_integer import JAVASCRIPT_SAFE_INTEGER_MAX
from database.sql.script import execute_sql_script


def apply_people_chat_schema(connection: sqlite3.Connection) -> None:
    maximum = JAVASCRIPT_SAFE_INTEGER_MAX
    execute_sql_script(
        connection,
        f"""
        CREATE TABLE people_directory (
            singleton INTEGER PRIMARY KEY CHECK(singleton = 1),
            revision INTEGER NOT NULL CHECK(revision BETWEEN 0 AND {maximum})
        ) STRICT;
        INSERT INTO people_directory VALUES (1, 0);

        CREATE TABLE people_catalogs (
            user_id INTEGER PRIMARY KEY CHECK(user_id BETWEEN 1 AND {maximum}),
            revision INTEGER NOT NULL CHECK(revision BETWEEN 0 AND {maximum})
        ) STRICT;

        CREATE TABLE people_threads (
            id TEXT PRIMARY KEY,
            first_id INTEGER NOT NULL CHECK(first_id BETWEEN 1 AND {maximum}),
            second_id INTEGER NOT NULL CHECK(second_id BETWEEN 1 AND {maximum}),
            tail INTEGER NOT NULL DEFAULT 0 CHECK(tail BETWEEN 0 AND {maximum}),
            revision INTEGER NOT NULL DEFAULT 0 CHECK(revision BETWEEN tail AND {maximum}),
            CHECK(first_id < second_id),
            UNIQUE(first_id, second_id),
            UNIQUE(id, first_id, second_id)
        ) STRICT;

        CREATE TABLE people_members (
            thread_id TEXT NOT NULL,
            first_id INTEGER NOT NULL,
            second_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL CHECK(user_id IN (first_id, second_id)),
            list_order INTEGER NOT NULL DEFAULT 0 CHECK(list_order BETWEEN 0 AND {maximum}),
            archived INTEGER NOT NULL DEFAULT 0 CHECK(archived IN (0, 1)),
            archive_revision INTEGER NOT NULL DEFAULT 0 CHECK(archive_revision BETWEEN 0 AND {maximum}),
            read_position INTEGER NOT NULL DEFAULT 0 CHECK(read_position BETWEEN 0 AND {maximum}),
            cleared_through INTEGER NOT NULL DEFAULT 0 CHECK(cleared_through BETWEEN 0 AND read_position),
            title TEXT CHECK(length(title) BETWEEN 1 AND 250),
            color TEXT CHECK(color IN ('red','yellow','purple','green','blue')),
            favorite INTEGER NOT NULL DEFAULT 0 CHECK(favorite IN (0,1)),
            PRIMARY KEY(thread_id, user_id),
            FOREIGN KEY(thread_id, first_id, second_id)
                REFERENCES people_threads(id, first_id, second_id) ON DELETE CASCADE
        ) STRICT, WITHOUT ROWID;
        CREATE INDEX people_member_catalog ON people_members(user_id, archived, list_order DESC, thread_id);

        CREATE TABLE people_drafts (
            thread_id TEXT NOT NULL,
            user_id INTEGER NOT NULL,
            revision INTEGER NOT NULL CHECK(revision BETWEEN 1 AND {maximum}),
            body TEXT NOT NULL CHECK(length(body) <= {CHAT_COMPOSER_TEXT_MAX_LENGTH}),
            PRIMARY KEY(thread_id, user_id),
            FOREIGN KEY(thread_id, user_id) REFERENCES people_members ON DELETE CASCADE
        ) STRICT, WITHOUT ROWID;

        CREATE TABLE people_messages (
            thread_id TEXT NOT NULL,
            position INTEGER NOT NULL CHECK(position BETWEEN 1 AND {maximum}),
            message_id TEXT NOT NULL UNIQUE,
            author_id INTEGER NOT NULL,
            request_id TEXT NOT NULL,
            draft_revision INTEGER NOT NULL CHECK(draft_revision BETWEEN 1 AND {maximum}),
            revision INTEGER NOT NULL CHECK(revision BETWEEN position AND {maximum}),
            body TEXT NOT NULL CHECK(length(body) <= {CHAT_COMPOSER_TEXT_MAX_LENGTH}),
            created_at_ms INTEGER NOT NULL,
            edited_at_ms INTEGER,
            deleted_at_ms INTEGER CHECK(deleted_at_ms IS NULL OR body = ''),
            PRIMARY KEY(thread_id, position),
            UNIQUE(author_id, request_id),
            UNIQUE(thread_id, author_id, draft_revision),
            UNIQUE(thread_id, revision),
            UNIQUE(thread_id, author_id, position),
            FOREIGN KEY(thread_id, author_id) REFERENCES people_members ON DELETE CASCADE
        ) STRICT, WITHOUT ROWID;
        CREATE INDEX people_live_incoming ON people_messages(thread_id, author_id, position)
            WHERE deleted_at_ms IS NULL;

        CREATE TABLE people_uploads (
            attachment_id TEXT PRIMARY KEY,
            thread_id TEXT NOT NULL,
            user_id INTEGER NOT NULL,
            request_id TEXT NOT NULL,
            binding TEXT NOT NULL CHECK(length(binding) = 64),
            display_name TEXT,
            storage_key TEXT UNIQUE,
            size_bytes INTEGER CHECK(size_bytes BETWEEN 0 AND {maximum}),
            digest TEXT CHECK(length(digest) = 64),
            expires_at_ms INTEGER NOT NULL,
            state TEXT NOT NULL CHECK(state IN ('ready', 'claimed', 'revoked', 'purged')),
            position INTEGER,
            ordinal INTEGER CHECK(ordinal >= 0),
            CHECK((position IS NULL) = (ordinal IS NULL)),
            CHECK(state != 'claimed' OR position IS NOT NULL),
            CHECK(state != 'ready' OR position IS NULL),
            CHECK((state = 'purged') = (storage_key IS NULL)),
            CHECK((state IN ('ready', 'claimed') AND display_name IS NOT NULL
                   AND size_bytes IS NOT NULL AND digest IS NOT NULL)
                OR (state IN ('revoked', 'purged') AND display_name IS NULL
                   AND size_bytes IS NULL AND digest IS NULL)),
            UNIQUE(user_id, request_id),
            UNIQUE(thread_id, user_id, attachment_id),
            UNIQUE(thread_id, position, ordinal),
            FOREIGN KEY(thread_id, user_id) REFERENCES people_members ON DELETE CASCADE,
            FOREIGN KEY(thread_id, user_id, position)
                REFERENCES people_messages(thread_id, author_id, position) ON DELETE CASCADE
        ) STRICT;
        CREATE INDEX people_upload_cleanup ON people_uploads(state, expires_at_ms, attachment_id);
        CREATE INDEX people_upload_capacity ON people_uploads(user_id, state, expires_at_ms);

        CREATE TABLE people_draft_files (
            thread_id TEXT NOT NULL,
            user_id INTEGER NOT NULL,
            ordinal INTEGER NOT NULL CHECK(ordinal >= 0),
            attachment_id TEXT NOT NULL,
            PRIMARY KEY(thread_id, user_id, ordinal),
            UNIQUE(attachment_id),
            FOREIGN KEY(thread_id, user_id) REFERENCES people_drafts ON DELETE CASCADE,
            FOREIGN KEY(thread_id, user_id, attachment_id)
                REFERENCES people_uploads(thread_id, user_id, attachment_id) ON DELETE CASCADE
        ) STRICT, WITHOUT ROWID;
        """,
    )


__all__ = ("apply_people_chat_schema",)
