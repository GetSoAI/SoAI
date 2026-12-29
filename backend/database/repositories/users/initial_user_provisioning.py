"""SoAI - Offline initial administrator transactions [backend/database/repositories/users/initial_user_provisioning.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3
from typing import Literal

from core.errors.exceptions import ConflictError, StateError
from core.users.bootstrap_state import BootstrapState
from core.users.user_id import is_strict_user_id, require_strict_user_id
from core.users.username import require_canonical_username
from database.core.savepoints import SQLiteSavepoint
from database.repositories.licensing.access_operation_supersession import (
    sync_read_blocking_access_operation,
)
from database.repositories.licensing.document_queries import sync_has_pending_document
from database.repositories.licensing.wizard import sync_read_wizard_draft
from database.repositories.users.user_count_queries import sync_read_bootstrap_state
from database.repositories.users.user_sync_creation import (
    sync_create_example_prompt,
    sync_create_user,
)


def sync_require_initial_user_eligibility(connection: sqlite3.Connection, edition: str) -> None:
    if sync_read_bootstrap_state(connection) is BootstrapState.INTEGRITY_ERROR:
        raise StateError("Initial setup is inconsistent. Repair it before provisioning.")
    if connection.execute("SELECT 1 FROM webui_users LIMIT 1").fetchone() is not None:
        raise ConflictError("An account already exists. Use password reset or sign in.")
    if (
        connection.execute(
            "SELECT 1 FROM webui_system_settings WHERE key = 'wizard_completed'"
        ).fetchone()
        is not None
    ):
        raise ConflictError("Initial setup has already been recorded. Use the existing account.")
    draft = sync_read_wizard_draft(connection, edition)
    if (
        draft["selected_access_flow"] is not None
        or sync_has_pending_document(connection)
        or sync_read_blocking_access_operation(connection) is not None
    ):
        raise ConflictError("Licensing setup is in progress. Complete the browser wizard first.")


def sync_provision_initial_user(
    connection: sqlite3.Connection,
    username: str,
    hashed_password: str,
    edition: str,
) -> tuple[str, int]:
    canonical_username = require_canonical_username(username)
    with SQLiteSavepoint(connection, "provision_initial_user"):
        sync_require_initial_user_eligibility(connection, edition)
        user = sync_create_user(connection, canonical_username, hashed_password, is_admin=True)
        user_id = require_strict_user_id(user["id"])
        sync_create_example_prompt(connection, user_id)
        connection.execute(
            "INSERT INTO webui_system_settings (key, value) VALUES ('wizard_completed', '1')"
        )
    return canonical_username, user_id


def sync_resolve_initial_user_outcome(
    connection: sqlite3.Connection,
    username: str,
    hashed_password: str,
    edition: str,
) -> Literal["committed", "not_committed", "unresolved"]:
    rows = connection.execute(
        "SELECT id, username, hashed_password, account_type, is_admin FROM webui_users LIMIT 2"
    ).fetchall()
    if not rows:
        try:
            sync_require_initial_user_eligibility(connection, edition)
        except (ConflictError, StateError):
            return "unresolved"
        return "not_committed"
    if len(rows) != 1:
        return "unresolved"
    user_id, stored_username, stored_hash, account_type, is_admin = rows[0]
    matching_administrator = (
        account_type == "human" and is_admin == 1 and is_strict_user_id(user_id)
    )
    if not matching_administrator or (
        stored_username != require_canonical_username(username)
        or stored_hash != hashed_password
        or sync_read_bootstrap_state(connection) is not BootstrapState.COMPLETE
    ):
        return "unresolved"
    return "committed"


__all__ = (
    "sync_provision_initial_user",
    "sync_require_initial_user_eligibility",
    "sync_resolve_initial_user_outcome",
)
