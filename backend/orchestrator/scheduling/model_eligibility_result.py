"""SoAI - Model eligibility decisions [backend/orchestrator/scheduling/model_eligibility_result.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from core.types.json import JSONDict
from orchestrator.scheduling.plugin_requirements import RequirementEvaluation

if TYPE_CHECKING:
    from core.errors.exceptions import ValidationError
    from orchestrator.scheduling.plugin_action_failure import PluginActionFailure

    type EligibilityStatus = Literal["eligible", "on_cooldown", "unavailable", "unsupported"]

__all__ = ("ModelEligibilityResult",)


@dataclass(frozen=True, slots=True)
class ModelEligibilityResult:
    status: EligibilityStatus
    model_info: JSONDict | None = None
    requirements: RequirementEvaluation | None = None
    deferral_reason: str | None = None
    failure: PluginActionFailure | None = None
    unavailable_due_to_failure: bool = False
    request_error: ValidationError | None = None
    missing_from_catalog: bool = False
