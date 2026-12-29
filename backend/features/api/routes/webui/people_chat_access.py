"""SoAI - Private messaging browser session authorization [backend/features/api/routes/webui/people_chat_access.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass

from fastapi import Depends, Request

from core.errors.exceptions import SecurityError
from core.people_chat.identity import PeopleSession
from core.people_chat.protocols import DatabasePeopleChatProtocol
from core.types.json import is_json_dict
from core.users.user_id import require_strict_user_id
from features.api.runtime.auth_request_state import require_request_auth_method
from features.api.runtime.context import ApiContext, resolve_api_context
from features.api.runtime.current_user import CurrentUser, get_current_user

__all__ = ("PeopleRequest", "people_request", "browser_people_session")


@dataclass(frozen=True, slots=True)
class PeopleRequest:
    session: PeopleSession
    database: DatabasePeopleChatProtocol


def people_request(
    request: Request,
    current_user: CurrentUser = Depends(get_current_user),
    context: ApiContext = Depends(resolve_api_context),
) -> PeopleRequest:
    session = browser_people_session(request, current_user)
    if not session:
        raise SecurityError("A browser session is required.")
    return PeopleRequest(session, context.dependencies.database_people_chat)


def browser_people_session(request: Request, current_user: CurrentUser) -> PeopleSession | None:
    if require_request_auth_method(request) != "jwt_cookie":
        return None
    claims = request.state.token_payload
    if not is_json_dict(claims):
        raise SecurityError("Invalid browser session.")
    username, jti = claims.get("sub"), claims.get("jti")
    user_id = require_strict_user_id(claims.get("uid"))
    if not isinstance(username, str) or not isinstance(jti, str) or user_id != current_user["id"]:
        raise SecurityError("Invalid browser session.")
    return PeopleSession(user_id, username, jti)
