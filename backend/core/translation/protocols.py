"""SoAI - Translation preparation and persistence interfaces [backend/core/translation/protocols.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

from core.translation.admission import (
    TranslationAdmission,
    TranslationReceipt,
    TranslationSubmission,
)
from core.translation.contracts import TranslationRequest
from core.translation.lifecycle import TranslationCheckpointWrite
from core.translation.manifest import TranslationBatch, TranslationManifest
from core.translation.segments import TranslationBatchResult, TranslationSourcePlan
from core.types.json import JSONDict

if TYPE_CHECKING:
    from core.errors.exceptions import SoAIError
    from core.models.model_context import ModelContext
    from core.runtime.instance_record import RuntimeInstanceRecord
    from core.translation.workspace import TranslationWorkspaceDraft


__all__ = (
    "TranslationAdmissionRepositoryProtocol",
    "TranslationPreparationProtocol",
    "TranslationRuntimeContextProtocol",
)


class TranslationPreparationProtocol(Protocol):
    async def plan_source(self, request: TranslationRequest) -> TranslationSourcePlan: ...

    async def prepare(
        self,
        request: TranslationRequest,
        model: JSONDict,
        context: ModelContext,
        *,
        source: TranslationSourcePlan | None = None,
    ) -> TranslationManifest: ...

    def build_payload(
        self,
        manifest: TranslationManifest,
        batch: TranslationBatch,
        *,
        repair: bool,
        omit_reasoning_effort: bool = False,
    ) -> JSONDict: ...

    async def validate_invocation(
        self,
        manifest: TranslationManifest,
        batch: TranslationBatch,
        *,
        repair: bool,
        payload: JSONDict,
        context: ModelContext,
        dispatch_context: ModelContext,
        role_policy: str,
        responses: bool,
        omit_reasoning_effort: bool = False,
    ) -> int: ...

    async def validate_output(
        self, manifest: TranslationManifest, batch: TranslationBatch, visible: str
    ) -> TranslationBatchResult: ...


class TranslationRuntimeContextProtocol(Protocol):
    async def __call__(self) -> RuntimeInstanceRecord | None: ...


class TranslationAdmissionRepositoryProtocol(Protocol):
    async def read_translation_workspace(self, user_id: int) -> JSONDict: ...

    async def save_translation_workspace(
        self, user_id: int, expected_revision: str | None, draft: TranslationWorkspaceDraft
    ) -> JSONDict: ...

    async def read_owned_translation(self, user_id: int, task_id: str) -> JSONDict: ...

    async def reject_invalid_translation_records(self) -> int: ...

    async def lookup_translation_submission(
        self, user_id: int, submission: TranslationSubmission
    ) -> TranslationReceipt | None: ...

    async def accept_translation(
        self, admission: TranslationAdmission, *, preflight_failure: SoAIError | None = None
    ) -> TranslationReceipt: ...

    async def write_translation_checkpoint(self, request: TranslationCheckpointWrite) -> bool: ...
