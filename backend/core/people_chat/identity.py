"""SoAI - People WebUI session and directory identity [backend/core/people_chat/identity.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass, field

from core.errors.exceptions import SecurityError
from core.users.user_id import require_strict_user_id
from core.users.username import require_canonical_username


class InactivePeopleSession(SecurityError):
    http_status = 401


@dataclass(frozen=True, slots=True)
class PeopleSession:
    user_id: int
    username: str
    jti: str = field(repr=False)

    def __post_init__(self) -> None:
        require_strict_user_id(self.user_id)
        if not self.jti or require_canonical_username(self.username) != self.username:
            raise SecurityError("Invalid People session.")


@dataclass(frozen=True, slots=True)
class DirectoryCursor:
    viewer_id: int
    boot_id: str
    revision: int
    prefix: str
    after: str


__all__ = ("InactivePeopleSession", "PeopleSession", "DirectoryCursor")
