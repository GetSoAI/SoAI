"""SoAI - Access policy request schema [backend/features/api/routes/system/access_policy_models.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from pydantic import BaseModel, Field

from core.state.access import AccessAction, AccessState

__all__ = ("AccessPolicyUpdate",)


class AccessPolicyUpdate(BaseModel):
    overrides: dict[AccessState, list[AccessAction]] = Field(
        default_factory=dict[AccessState, list[AccessAction]],
    )
