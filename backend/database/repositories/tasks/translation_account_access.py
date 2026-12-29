"""SoAI - Transactional translation account authorization [backend/database/repositories/tasks/translation_account_access.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3

from core.errors.exceptions import SecurityError
from core.state.human_account_actions import resolve_human_account_actions
from core.translation.admission import TRANSLATION_ACCESS_ACTIONS
from core.translation.request_errors import build_translation_request_error
from core.types.json import JSONDict, JSONValue
from database.repositories.tasks.account_access import load_human_account_policy

__all__ = ("require_translation_account_access", "require_translation_account_policy")


def require_translation_account_access(connection: sqlite3.Connection, user_id: int) -> None:
    require_translation_account_policy(*load_human_account_policy(connection, user_id))


def require_translation_account_policy(user: JSONDict | None, overrides: JSONValue) -> None:
    if user is None:
        raise build_translation_request_error(
            SecurityError(
                "The translation account is no longer active. Sign in with an active account."
            )
        )
    if not TRANSLATION_ACCESS_ACTIONS.issubset(resolve_human_account_actions(user, overrides)):
        raise build_translation_request_error(
            SecurityError(
                "Your account lacks translation permissions. Ask an administrator to review access."
            )
        )
