"""SoAI - Account-owned translation workspace schema [backend/database/schema_scripts/translation_workspace.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3

__all__ = ("apply_translation_workspace_schema",)


def apply_translation_workspace_schema(connection: sqlite3.Connection) -> None:
    connection.execute("""
        CREATE TABLE IF NOT EXISTS webui_translation_workspaces (
            user_id INTEGER PRIMARY KEY REFERENCES webui_users(id) ON DELETE CASCADE,
            revision TEXT NOT NULL CHECK(length(revision) = 32),
            draft TEXT NOT NULL CHECK(json_valid(draft)),
            task_id TEXT,
            outcome TEXT CHECK(outcome IN ('complete', 'partial', 'failed', 'cancelled')),
            output TEXT,
            CHECK(task_id IS NULL OR outcome IS NULL),
            CHECK((output IS NOT NULL) = (outcome IS 'complete'))
        ) STRICT
    """)
