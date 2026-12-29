"""SoAI - Current human account action resolution [backend/core/state/human_account_actions.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.errors.exceptions import StateError
from core.state.access import AccessAction, AccessState
from core.state.access_policy_effective import resolve_effective_actions
from core.state.access_policy_overrides import decode_access_policy_overrides, merge_access_policy
from core.types.json import JSONDict, JSONValue

__all__ = (
    "resolve_human_role_actions",
    "resolve_human_account_actions",
)


def resolve_human_account_actions(user: JSONDict, overrides: JSONValue) -> frozenset[AccessAction]:
    administrator = user.get("is_admin")
    if not isinstance(administrator, bool):
        raise StateError("Human account is missing its current role.")
    return resolve_human_role_actions(overrides)[administrator]


def resolve_human_role_actions(overrides: JSONValue) -> dict[bool, frozenset[AccessAction]]:
    policy = merge_access_policy(decode_access_policy_overrides(overrides))
    return {
        administrator: _cookie_actions(policy[state])
        for administrator, state in ((True, AccessState.ADMIN), (False, AccessState.STANDARD))
    }


def _cookie_actions(allowed: frozenset[AccessAction]) -> frozenset[AccessAction]:
    return resolve_effective_actions(
        auth_method="jwt_cookie",
        granted_actions=frozenset(),
        allowed_actions=allowed,
    )
