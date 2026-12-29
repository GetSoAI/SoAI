"""SoAI - Durable translation invocation checkpoints [backend/core/translation/checkpoint.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass, replace
from enum import StrEnum
from typing import TYPE_CHECKING

from core.errors.exceptions import StateError, ValidationError
from core.serialization.sha256_hexdigest import is_canonical_sha256_hexdigest
from core.translation.contracts import MAX_RESULT_BYTES, MAX_SEGMENTS, utf8_size
from core.translation.provenance import TranslationInvocationProvenance
from core.translation.recovery import TRANSLATION_CLOCK_ROLLBACK_MESSAGE
from core.translation.request_errors import build_translation_request_error
from core.translation.segments import TranslationBatchResult, ValidatedTranslationSegment
from core.types.json import is_json_dict
from core.validation.epoch import require_unix_epoch_ms
from core.validation.strict_numbers import require_non_negative_int_strict
from core.validation.strings import require_canonical_trimmed_json_text

if TYPE_CHECKING:
    from core.types.json import JSONDict, JSONValue

__all__ = (
    "MAX_TRANSPORT_CALLS",
    "TRANSLATION_RECORD_VERSION",
    "TranslationCaptureType",
    "TranslationCheckpoint",
    "TranslationInvocationState",
)


TRANSLATION_RECORD_VERSION = 1
MAX_TRANSPORT_CALLS = 3


class TranslationInvocationState(StrEnum):
    READY = "ready"
    INVOKED = "invoked"
    CAPTURED = "captured"


class TranslationCaptureType(StrEnum):
    VALIDATED = "validated"
    INVALID_ENVELOPE = "invalid_envelope"
    INVALID_SEGMENT = "invalid_segment"
    INCOMPLETE = "incomplete"
    NOT_EXECUTED = "not_executed"
    REASONING_PARAMETER_REJECTED = "reasoning_parameter_rejected"


@dataclass(frozen=True, slots=True)
class TranslationCheckpoint:
    manifest_fingerprint: str
    observed_at_ms: int
    sequence: int = 0
    generation: int = 0
    batch_index: int = 0
    calls: int = 0
    repair_requested: bool = False
    state: TranslationInvocationState = TranslationInvocationState.READY
    capture: TranslationCaptureType | None = None
    segments: tuple[ValidatedTranslationSegment, ...] = ()
    failed_ids: tuple[str, ...] = ()
    provenance: tuple[TranslationInvocationProvenance, ...] = ()
    omit_reasoning_effort: bool = False

    def __post_init__(self) -> None:
        for counter in (self.sequence, self.generation, self.batch_index, self.calls):
            require_non_negative_int_strict(
                counter, error_message="Translation counters must be strict integers."
            )
        if (
            not isinstance(self.omit_reasoning_effort, bool)
            or not isinstance(self.repair_requested, bool)
            or not isinstance(self.state, TranslationInvocationState)
        ):
            raise ValidationError("Translation invocation mode or state is invalid.")
        if not is_canonical_sha256_hexdigest(self.manifest_fingerprint):
            raise ValidationError("Translation checkpoint has an invalid manifest fingerprint.")
        require_unix_epoch_ms(
            self.observed_at_ms, error_message="Invalid translation checkpoint time."
        )
        if (
            not 0 <= self.batch_index < MAX_SEGMENTS
            or not 0 <= self.calls <= MAX_TRANSPORT_CALLS
            or self.generation < 0
            or self.sequence < self.generation
        ):
            raise ValidationError("Translation checkpoint counters are invalid.")
        if (self.state is TranslationInvocationState.CAPTURED) != (self.capture is not None) or (
            self.state is not TranslationInvocationState.READY and self.calls == 0
        ):
            raise ValidationError("Translation checkpoint invocation state is inconsistent.")
        if (self.capture is TranslationCaptureType.INVALID_SEGMENT) != bool(self.failed_ids):
            raise ValidationError("Translation checkpoint has inconsistent failed segments.")
        if self.capture is TranslationCaptureType.REASONING_PARAMETER_REJECTED and (
            not self.omit_reasoning_effort or self.calls >= MAX_TRANSPORT_CALLS
        ):
            raise ValidationError("Translation reasoning rejection cannot continue.")
        ids = [segment.id for segment in self.segments]
        if (
            len(ids) > MAX_SEGMENTS
            or len(set(ids)) != len(ids)
            or len(set(self.failed_ids)) != len(self.failed_ids)
            or set(ids).intersection(self.failed_ids)
        ):
            raise ValidationError(
                "Translation checkpoint contains inconsistent segment identities."
            )

    @property
    def may_have_executed(self) -> bool:
        return self.state is TranslationInvocationState.INVOKED

    @property
    def can_replay(self) -> bool:
        return self.state is TranslationInvocationState.READY

    def claim(self, now_ms: int) -> TranslationCheckpoint:
        if self.state is not TranslationInvocationState.READY or self.calls == MAX_TRANSPORT_CALLS:
            raise StateError("Translation invocation cannot claim its execution checkpoint.")
        if now_ms < self.observed_at_ms:
            raise build_translation_request_error(
                ValidationError(TRANSLATION_CLOCK_ROLLBACK_MESSAGE)
            )
        return replace(
            self,
            sequence=self.sequence + 1,
            observed_at_ms=now_ms,
            calls=self.calls + 1,
            state=TranslationInvocationState.INVOKED,
        )

    def capture_result(
        self,
        capture: TranslationCaptureType,
        result: TranslationBatchResult,
        now_ms: int,
        provenance: TranslationInvocationProvenance | None = None,
    ) -> TranslationCheckpoint:
        if self.state is not TranslationInvocationState.INVOKED:
            raise StateError("Translation result cannot claim its invocation checkpoint.")
        if (
            capture is TranslationCaptureType.REASONING_PARAMETER_REJECTED
            and self.omit_reasoning_effort
        ):
            raise StateError("Translation already omitted the rejected reasoning parameter.")
        if capture not in (
            TranslationCaptureType.VALIDATED,
            TranslationCaptureType.INVALID_SEGMENT,
        ) and (result.translated or result.failed_ids):
            raise StateError("A rejected translation envelope cannot commit segment data.")
        segments = (*self.segments, *result.translated)
        if (
            sum(utf8_size(segment.text, field="Translation") for segment in segments)
            > MAX_RESULT_BYTES
        ):
            raise build_translation_request_error(
                ValidationError(
                    "The combined translation exceeds its output limit. Split the source and retry."
                )
            )
        return replace(
            self,
            observed_at_ms=max(self.observed_at_ms, now_ms),
            sequence=self.sequence + 1,
            state=TranslationInvocationState.CAPTURED,
            capture=capture,
            omit_reasoning_effort=(
                self.omit_reasoning_effort
                or capture is TranslationCaptureType.REASONING_PARAMETER_REJECTED
            ),
            segments=segments,
            failed_ids=result.failed_ids,
            provenance=(
                (*self.provenance, provenance) if provenance is not None else self.provenance
            ),
        )

    def continue_after_cleanup(self, *, batch_count: int) -> TranslationCheckpoint | None:
        if self.state is not TranslationInvocationState.CAPTURED:
            return None
        next_batch = self.batch_index
        calls = self.calls
        repair = self.repair_requested
        if self.capture is TranslationCaptureType.VALIDATED and next_batch + 1 < batch_count:
            next_batch += 1
            calls = 0
            repair = False
        elif (
            self.capture
            in (TranslationCaptureType.INVALID_ENVELOPE, TranslationCaptureType.INVALID_SEGMENT)
            and not repair
            and calls < MAX_TRANSPORT_CALLS
        ):
            repair = True
        elif (
            self.capture
            not in (
                TranslationCaptureType.NOT_EXECUTED,
                TranslationCaptureType.REASONING_PARAMETER_REJECTED,
            )
            or calls >= MAX_TRANSPORT_CALLS
        ):
            return None
        return replace(
            self,
            sequence=self.sequence + 1,
            generation=self.generation + 1,
            batch_index=next_batch,
            calls=calls,
            repair_requested=repair,
            state=TranslationInvocationState.READY,
            capture=None,
            failed_ids=(),
        )

    def to_dict(self) -> JSONDict:
        return {
            "contract_version": TRANSLATION_RECORD_VERSION,
            "manifest_fingerprint": self.manifest_fingerprint,
            "observed_at_ms": self.observed_at_ms,
            "sequence": self.sequence,
            "generation": self.generation,
            "batch_index": self.batch_index,
            "calls": self.calls,
            "repair_requested": self.repair_requested,
            "state": self.state.value,
            "capture": self.capture.value if self.capture is not None else None,
            "segments": [{"id": segment.id, "text": segment.text} for segment in self.segments],
            "failed_ids": list(self.failed_ids),
            "provenance": [invocation.to_dict() for invocation in self.provenance],
            **({"omit_reasoning_effort": True} if self.omit_reasoning_effort else {}),
        }

    @classmethod
    def from_dict(cls, value: JSONValue) -> TranslationCheckpoint:
        if not is_json_dict(value) or set(value) - {"omit_reasoning_effort"} != {
            "contract_version",
            "manifest_fingerprint",
            "observed_at_ms",
            "sequence",
            "generation",
            "batch_index",
            "calls",
            "repair_requested",
            "state",
            "capture",
            "segments",
            "failed_ids",
            "provenance",
        }:
            raise ValidationError("Translation checkpoint fields are invalid.")
        if (
            require_non_negative_int_strict(
                value["contract_version"],
                error_message="Translation checkpoint version is invalid.",
            )
            != TRANSLATION_RECORD_VERSION
        ):
            raise ValidationError("Translation checkpoint version is unsupported.")
        raw_state = value["state"]
        raw_capture = value["capture"]
        if not isinstance(raw_state, str) or (
            raw_capture is not None and not isinstance(raw_capture, str)
        ):
            raise ValidationError("Translation checkpoint invocation state is invalid.")
        try:
            state = TranslationInvocationState(raw_state)
            capture = TranslationCaptureType(raw_capture) if raw_capture is not None else None
        except ValueError as exception:
            raise ValidationError(
                "Translation checkpoint invocation state is invalid."
            ) from exception
        repair = value["repair_requested"]
        omit_reasoning_effort = value.get("omit_reasoning_effort", False)
        if not isinstance(repair, bool) or not isinstance(omit_reasoning_effort, bool):
            raise ValidationError("Translation checkpoint repair mode is invalid.")
        raw_segments = value["segments"]
        raw_failures = value["failed_ids"]
        raw_provenance = value["provenance"]
        if (
            not isinstance(raw_provenance, list)
            or len(raw_provenance) > MAX_SEGMENTS * MAX_TRANSPORT_CALLS
        ):
            raise ValidationError("Invalid translation provenance count.")
        if not isinstance(raw_segments, list) or not isinstance(raw_failures, list):
            raise ValidationError("Translation checkpoint segment fields are invalid.")
        return cls(
            manifest_fingerprint=require_canonical_trimmed_json_text(
                value["manifest_fingerprint"],
                error_message="Translation manifest fingerprint is invalid.",
            ),
            observed_at_ms=require_unix_epoch_ms(
                value["observed_at_ms"], error_message="Translation checkpoint time is invalid."
            ),
            sequence=_counter(value, "sequence"),
            generation=_counter(value, "generation"),
            batch_index=_counter(value, "batch_index"),
            calls=_counter(value, "calls"),
            repair_requested=repair,
            omit_reasoning_effort=omit_reasoning_effort,
            state=state,
            capture=capture,
            segments=tuple(_decode_segment(segment) for segment in raw_segments),
            provenance=tuple(
                TranslationInvocationProvenance.from_dict(invocation)
                for invocation in raw_provenance
            ),
            failed_ids=tuple(
                require_canonical_trimmed_json_text(
                    entry, error_message="Failed translation segment ID is invalid."
                )
                for entry in raw_failures
            ),
        )


def _counter(record: JSONDict, field: str) -> int:
    return require_non_negative_int_strict(
        record[field], error_message=f"Translation checkpoint {field} is invalid."
    )


def _decode_segment(value: JSONValue) -> ValidatedTranslationSegment:
    if (
        not is_json_dict(value)
        or set(value) != {"id", "text"}
        or not isinstance(value["text"], str)
    ):
        raise ValidationError("A persisted translation segment is invalid.")
    return ValidatedTranslationSegment(
        require_canonical_trimmed_json_text(
            value["id"], error_message="Translation segment ID is invalid."
        ),
        value["text"],
    )
