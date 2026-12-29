"""SoAI - Accepted translation checkpoint coverage invariants [backend/core/translation/execution_contract.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import replace

from core.errors.exceptions import StateError
from core.translation.checkpoint import TranslationCaptureType, TranslationCheckpoint
from core.translation.manifest import TranslationBatch, TranslationManifest, translation_fingerprint

__all__ = (
    "select_translation_batch",
    "select_translation_checkpoint",
    "validate_translation_checkpoint",
)


def select_translation_checkpoint(
    current: TranslationCheckpoint, incoming: TranslationCheckpoint
) -> TranslationCheckpoint:
    if current.manifest_fingerprint != incoming.manifest_fingerprint:
        raise StateError("Translation checkpoint cannot replace its accepted manifest.")
    if incoming.sequence < current.sequence:
        return current
    if incoming.sequence == current.sequence:
        if incoming != current:
            raise StateError("Equal translation checkpoint revisions disagree.")
        return current
    backwards = (
        incoming.generation < current.generation
        or incoming.batch_index < current.batch_index
        or incoming.observed_at_ms < current.observed_at_ms
    )
    discarded_evidence = (
        (current.omit_reasoning_effort and not incoming.omit_reasoning_effort)
        or incoming.segments[: len(current.segments)] != current.segments
        or incoming.provenance[: len(current.provenance)] != current.provenance
    )
    if backwards or discarded_evidence:
        raise StateError("Translation checkpoint would discard accepted execution evidence.")
    return incoming


def validate_translation_checkpoint(
    manifest: TranslationManifest,
    checkpoint: TranslationCheckpoint,
    *,
    manifest_fingerprint: str | None = None,
) -> None:
    fingerprint = (
        translation_fingerprint(manifest.to_dict())
        if manifest_fingerprint is None
        else manifest_fingerprint
    )
    if checkpoint.manifest_fingerprint != fingerprint or checkpoint.batch_index >= len(
        manifest.batches
    ):
        raise StateError("Translation checkpoint has a different accepted manifest.")
    completed = tuple(segment.id for segment in checkpoint.segments)
    previous = tuple(
        segment.id
        for batch in manifest.batches[: checkpoint.batch_index]
        for segment in batch.segments
    )
    current = tuple(segment.id for segment in manifest.batches[checkpoint.batch_index].segments)
    if not set(previous).issubset(completed) or not set(completed).issubset((*previous, *current)):
        raise StateError("Translation checkpoint has inconsistent completed source coverage.")
    translated = tuple(identity for identity in current if identity in completed)
    if checkpoint.capture is TranslationCaptureType.VALIDATED:
        valid = translated == current and not checkpoint.failed_ids
    elif checkpoint.capture is TranslationCaptureType.INVALID_SEGMENT:
        valid = checkpoint.failed_ids == tuple(
            identity for identity in current if identity not in translated
        )
    else:
        valid = (not translated or checkpoint.repair_requested) and not checkpoint.failed_ids
    if not valid or any(not segment.text for segment in checkpoint.segments):
        raise StateError("Translation checkpoint has inconsistent invocation results.")


def select_translation_batch(
    manifest: TranslationManifest, checkpoint: TranslationCheckpoint
) -> TranslationBatch:
    validate_translation_checkpoint(manifest, checkpoint)
    batch = manifest.batches[checkpoint.batch_index]
    completed = {segment.id for segment in checkpoint.segments}
    return replace(
        batch, segments=tuple(segment for segment in batch.segments if segment.id not in completed)
    )
