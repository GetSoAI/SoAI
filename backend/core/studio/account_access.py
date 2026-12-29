"""SoAI - Current Studio account permission policy [backend/core/studio/account_access.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING, NoReturn

from core.errors.exceptions import SecurityError
from core.errors.payload import ErrorPublicPayload
from core.errors.public_projection import apply_public_error_payload
from core.state.access import AccessAction
from core.state.human_account_actions import resolve_human_account_actions
from core.studio.follow_up_upscale import requested_follow_up_upscale
from core.types.json import JSONDict, JSONValue

if TYPE_CHECKING:
    from core.media.image_contracts import ImageRequest

__all__ = (
    "STUDIO_ARTIFACT_ACTIONS",
    "STUDIO_DELETION_ACTIONS",
    "STUDIO_READ_ACTIONS",
    "STUDIO_RENAME_ACTIONS",
    "resolve_studio_rename_access",
    "STUDIO_SUBMISSION_ACTIONS",
    "require_studio_request_actions",
    "resolve_studio_account_access",
    "resolve_studio_artifact_access",
    "resolve_studio_deletion_access",
    "resolve_studio_deletion_receipt_access",
    "resolve_studio_read_access",
    "resolve_studio_request_access",
    "resolve_studio_submission_actions",
    "studio_admission_requires_file_read",
    "studio_execution_requires_file_read",
)

STUDIO_READ_ACTIONS: frozenset[AccessAction] = frozenset(
    {AccessAction.OPENAI_API, AccessAction.MODEL_READ}
)
STUDIO_RENAME_ACTIONS: frozenset[AccessAction] = frozenset(
    (*STUDIO_READ_ACTIONS, AccessAction.TASK_MANAGEMENT)
)
_STUDIO_CREATION_WRITE_ACTIONS: frozenset[AccessAction] = frozenset(
    (*STUDIO_RENAME_ACTIONS, AccessAction.FILE_EXPLORER_WRITE)
)
STUDIO_DELETION_ACTIONS = _STUDIO_CREATION_WRITE_ACTIONS
STUDIO_SUBMISSION_ACTIONS = _STUDIO_CREATION_WRITE_ACTIONS
STUDIO_ARTIFACT_ACTIONS: frozenset[AccessAction] = frozenset({AccessAction.FILE_EXPLORER_READ})


def studio_admission_requires_file_read(request: ImageRequest) -> bool:
    return (
        studio_execution_requires_file_read(request)
        or requested_follow_up_upscale(request) is not None
    )


def studio_execution_requires_file_read(request: ImageRequest) -> bool:
    return request.operation != "image_generation"


def resolve_studio_submission_actions(*, read_inputs: bool) -> frozenset[AccessAction]:
    if read_inputs:
        return STUDIO_SUBMISSION_ACTIONS | STUDIO_ARTIFACT_ACTIONS
    return STUDIO_SUBMISSION_ACTIONS


def resolve_studio_account_access(
    user: JSONDict | None,
    stored_overrides: JSONValue,
    *,
    read_inputs: bool,
) -> JSONDict:
    return _require_studio_actions(
        user, stored_overrides, resolve_studio_submission_actions(read_inputs=read_inputs)
    )


def resolve_studio_request_access(
    user: JSONDict | None,
    stored_overrides: JSONValue,
    request_actions: frozenset[AccessAction] | None,
    *,
    read_inputs: bool,
) -> JSONDict:
    required = resolve_studio_submission_actions(read_inputs=read_inputs)
    if request_actions is not None:
        require_studio_request_actions(request_actions, required)
    return _require_studio_actions(user, stored_overrides, required)


def resolve_studio_read_access(
    user: JSONDict | None, stored_overrides: JSONValue
) -> tuple[JSONDict, bool]:
    account, actions = _resolve_studio_actions(user, stored_overrides, STUDIO_READ_ACTIONS)
    return account, AccessAction.FILE_EXPLORER_READ in actions


def resolve_studio_rename_access(user: JSONDict | None, policy: JSONValue) -> JSONDict:
    return _require_studio_actions(user, policy, STUDIO_RENAME_ACTIONS)


def resolve_studio_deletion_receipt_access(
    user: JSONDict | None, policy: JSONValue
) -> tuple[JSONDict, bool]:
    account, actions = _resolve_studio_actions(user, policy, STUDIO_RENAME_ACTIONS)
    return account, AccessAction.FILE_EXPLORER_READ in actions


def resolve_studio_deletion_access(user: JSONDict | None, policy: JSONValue) -> JSONDict:
    return _require_studio_actions(user, policy, STUDIO_DELETION_ACTIONS)


def resolve_studio_artifact_access(user: JSONDict | None, stored_overrides: JSONValue) -> JSONDict:
    return _require_studio_actions(user, stored_overrides, STUDIO_ARTIFACT_ACTIONS)


def require_studio_request_actions(
    request_actions: frozenset[AccessAction], required: frozenset[AccessAction]
) -> None:
    missing = required.difference(request_actions)
    if missing:
        _raise_studio_access_denied(
            (
                "The credential used for this request does not allow this image operation. "
                "Use a credential that includes the listed permissions."
            ),
            "credential_restricted",
            missing,
        )


def _require_studio_actions(
    user: JSONDict | None, stored_overrides: JSONValue, required: frozenset[AccessAction]
) -> JSONDict:
    account, _ = _resolve_studio_actions(user, stored_overrides, required)
    return account


def _resolve_studio_actions(
    user: JSONDict | None, stored_overrides: JSONValue, required: frozenset[AccessAction]
) -> tuple[JSONDict, frozenset[AccessAction]]:
    if user is None:
        _raise_studio_access_denied(
            "Your account is no longer available. Sign in with an active account.",
            "account_unavailable",
            frozenset(),
        )
    actions = resolve_human_account_actions(user, stored_overrides)
    missing = required.difference(actions)
    if missing:
        _raise_studio_access_denied(
            (
                "Your current permissions do not allow this image operation. "
                "Ask an administrator to review your permissions for this operation."
            ),
            "permissions_changed",
            missing,
        )
    return user, actions


def _raise_studio_access_denied(
    message: str, reason: str, missing: frozenset[AccessAction]
) -> NoReturn:
    error = SecurityError("Studio account authorization rejected the operation.")
    details: JSONDict = {"reason": reason}
    if missing:
        details["missing_actions"] = sorted(action.value for action in missing)
    apply_public_error_payload(
        error,
        ErrorPublicPayload(code=error.code, message=message, details=details, http_status=403),
    )
    raise error
