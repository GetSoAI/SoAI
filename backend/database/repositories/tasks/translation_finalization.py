"""SoAI - Translation terminal result authority [backend/database/repositories/tasks/translation_finalization.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from core.errors.exceptions import StateError, ValidationError
from core.serialization.json_parsing import parse_json_dict
from core.tasks.enums import TaskStatus
from core.tasks.orchestration_context import OrchestrationContext
from core.tasks.type_catalog import TASK_TYPE_TEXT_TRANSLATION
from core.translation.admission import TRANSLATION_MANIFEST_KEY
from core.translation.checkpoint import TranslationCaptureType
from core.translation.execution_contract import validate_translation_checkpoint
from core.translation.lifecycle import TranslationFinalizationClaim
from core.translation.manifest import TranslationManifest, translation_fingerprint
from core.translation.results import build_owned_translation_result
from core.types.json import JSONDict
from core.users.user_id import require_strict_user_id
from database.core.sqlite_values import SQLiteRowDict
from database.repositories.tasks.translation_account_access import (
    require_translation_account_access,
)

__all__ = ("TranslationTerminalDecision", "resolve_translation_finalization")


@dataclass(frozen=True, slots=True)
class TranslationTerminalDecision:
    authorized: bool
    result: JSONDict | None = None


def resolve_translation_finalization(
    connection: sqlite3.Connection,
    row: SQLiteRowDict | None,
    status: str,
    claim: TranslationFinalizationClaim | None,
    now_ms: int,
) -> TranslationTerminalDecision:
    if row is None or row.get("task_type") != TASK_TYPE_TEXT_TRANSLATION:
        return TranslationTerminalDecision(claim is None)
    if (
        row.get("status") in (TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED)
        or claim is None
    ):
        return TranslationTerminalDecision(False)
    metadata_json = row.get("metadata")
    if not isinstance(metadata_json, str):
        raise StateError("Translation finalization requires accepted task metadata.")
    metadata = parse_json_dict(metadata_json, reject_duplicate_keys=True)
    manifest = TranslationManifest.from_dict(metadata.get(TRANSLATION_MANIFEST_KEY))
    checkpoint = claim.checkpoint
    fingerprint = None
    if manifest.batches:
        context_json = row.get("orchestration_state")
        if not isinstance(context_json, str) or checkpoint is None:
            return TranslationTerminalDecision(False)
        context = OrchestrationContext.from_persisted_dict(
            parse_json_dict(context_json, reject_duplicate_keys=True)
        )
        if context.tracking_id != claim.tracking_id or context.translation_checkpoint != checkpoint:
            return TranslationTerminalDecision(False)
        fingerprint = translation_fingerprint(manifest.to_dict())
        if checkpoint.manifest_fingerprint != fingerprint:
            return TranslationTerminalDecision(False)
        validate_translation_checkpoint(manifest, checkpoint, manifest_fingerprint=fingerprint)
    elif checkpoint is not None or claim.tracking_id is not None or status != TaskStatus.COMPLETED:
        return TranslationTerminalDecision(False)
    if row.get("cancellation_requested_at_ms") is not None and status != TaskStatus.CANCELLED:
        return TranslationTerminalDecision(False)
    if status == TaskStatus.COMPLETED:
        if checkpoint is not None and now_ms < checkpoint.observed_at_ms:
            raise ValidationError(
                "The system clock moved behind the translation checkpoint. Correct the clock before submitting again."
            )
        if checkpoint is not None and (
            checkpoint.capture is not TranslationCaptureType.VALIDATED
            or checkpoint.batch_index + 1 != len(manifest.batches)
        ):
            return TranslationTerminalDecision(False)
        require_translation_account_access(connection, require_strict_user_id(row.get("user_id")))
    return TranslationTerminalDecision(
        True,
        build_owned_translation_result(
            manifest, checkpoint, TaskStatus(status), manifest_fingerprint=fingerprint
        ),
    )
