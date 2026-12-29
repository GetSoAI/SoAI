"""SoAI - Translation request identity and durable admission [backend/core/translation/admission.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.errors.exceptions import ValidationError
from core.mutations.identifiers import require_mutation_request_id
from core.runtime.soai_identifiers import build_soai_id
from core.serialization.sha256_hexdigest import is_canonical_sha256_hexdigest
from core.state.access import AccessAction
from core.translation.manifest import translation_fingerprint
from core.translation.workspace import TranslationWorkspaceClaim
from core.types.dict import FrozenJsonDict, freeze_json_dict
from core.types.json import is_json_dict
from core.users.user_id import require_strict_user_id
from core.validation.strings import require_canonical_trimmed_json_text

if TYPE_CHECKING:
    from core.database.task_requests import (
        CreateDurableInferenceTaskRequest,
        CreateUnifiedTaskRequest,
    )
    from core.runtime.request_context import RequestContext
    from core.tasks.admission_authority import TaskAdmissionAuthority
    from core.types.json import JSONDict, JSONValue

__all__ = (
    "TRANSLATION_ACCESS_ACTIONS",
    "TRANSLATION_MANIFEST_KEY",
    "TRANSLATION_SUBMISSION_KEY",
    "TranslationAdmission",
    "TranslationOperationRequest",
    "TranslationReceipt",
    "TranslationSubmission",
)


TRANSLATION_SUBMISSION_KEY = "translation_submission"
TRANSLATION_MANIFEST_KEY = "translation_manifest"
TRANSLATION_ACCESS_ACTIONS = frozenset(
    {AccessAction.OPENAI_API, AccessAction.MODEL_READ, AccessAction.TASK_MANAGEMENT}
)


@dataclass(frozen=True, slots=True)
class TranslationSubmission:
    request_id: str
    runtime_id: str
    fingerprint: str

    def __post_init__(self) -> None:
        require_mutation_request_id(self.request_id)
        require_canonical_trimmed_json_text(
            self.runtime_id, error_message="Invalid translation runtime identity."
        )
        if not is_canonical_sha256_hexdigest(self.fingerprint):
            raise ValidationError("Invalid translation request fingerprint.")

    def task_id(self, user_id: int) -> str:
        return build_soai_id(("translation", str(require_strict_user_id(user_id)), self.request_id))

    def to_dict(self) -> JSONDict:
        return {
            "request_id": self.request_id,
            "runtime_id": self.runtime_id,
            "fingerprint": self.fingerprint,
        }

    @classmethod
    def from_dict(cls, value: JSONValue) -> TranslationSubmission:
        if not is_json_dict(value) or set(value) != {"request_id", "runtime_id", "fingerprint"}:
            raise ValidationError("Invalid translation submission identity.")
        return cls(
            require_canonical_trimmed_json_text(
                value["request_id"], error_message="Invalid translation request identity."
            ),
            require_canonical_trimmed_json_text(
                value["runtime_id"], error_message="Invalid translation runtime identity."
            ),
            require_canonical_trimmed_json_text(
                value["fingerprint"], error_message="Invalid translation fingerprint."
            ),
        )


@dataclass(frozen=True, slots=True)
class TranslationOperationRequest:
    submission: TranslationSubmission
    supplied: FrozenJsonDict
    user_id: int
    request_context: RequestContext
    workspace: TranslationWorkspaceClaim | None = None

    @classmethod
    def from_envelope(
        cls,
        envelope: JSONDict,
        *,
        user_id: int,
        request_context: RequestContext,
        workspace: TranslationWorkspaceClaim | None = None,
    ) -> TranslationOperationRequest:
        if set(envelope) != {"request_id", "runtime_id", "request"} or not is_json_dict(
            envelope["request"]
        ):
            raise ValidationError(
                "Translation admission requires request_id, runtime_id, and request."
            )
        supplied = freeze_json_dict(envelope["request"])
        return cls(
            TranslationSubmission(
                require_canonical_trimmed_json_text(
                    envelope["request_id"], error_message="Invalid translation request identity."
                ),
                require_canonical_trimmed_json_text(
                    envelope["runtime_id"], error_message="Invalid translation runtime identity."
                ),
                translation_fingerprint(
                    dict(supplied)
                    if workspace is None
                    else {"workspace_revision": workspace.revision, "request": dict(supplied)}
                ),
            ),
            supplied,
            require_strict_user_id(user_id),
            request_context,
            workspace,
        )


@dataclass(frozen=True, slots=True)
class TranslationAdmission:
    submission: TranslationSubmission
    user_id: int
    authority: TaskAdmissionAuthority
    task: CreateUnifiedTaskRequest | None
    inference: CreateDurableInferenceTaskRequest | None
    workspace: TranslationWorkspaceClaim | None = None


@dataclass(frozen=True, slots=True)
class TranslationReceipt:
    task_id: str
    created: bool
