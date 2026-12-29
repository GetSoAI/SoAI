"""SoAI - Studio outbox event decoding [backend/app/background/domain_event_outbox_studio_decoding.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Callable

from app.background.outbox_payload_parsing import (
    coerce_outbox_int,
    coerce_outbox_str,
    coerce_outbox_str_tuple,
)
from core.errors.exceptions import ValidationError
from core.events.types_base import Event
from core.events.types_tasks import (
    STUDIO_ACCOUNT_CLEANUP_EVENT_TYPE,
    STUDIO_CREATIONS_CHANGED_EVENT_TYPE,
    STUDIO_DELETION_EVENT_TYPE,
    STUDIO_DELETION_INVALIDATIONS_EVENT_TYPE,
    STUDIO_FOLLOW_UP_EVENT_TYPE,
    StudioAccountCleanupRequestedEvent,
    StudioCreationsChangedEvent,
    StudioDeletionInvalidationsRequestedEvent,
    StudioDeletionRequestedEvent,
    StudioFollowUpUpscaleRequestedEvent,
)
from core.mutations.identifiers import require_mutation_request_id
from core.tasks.identifiers import require_task_id
from core.types.json import JSONDict
from core.users.user_id import require_strict_user_id

__all__ = ("STUDIO_OUTBOX_DECODERS",)


def _account_cleanup(decoded: JSONDict, event_id: str, timestamp: float) -> Event:
    after_task_id = decoded.get("after_task_id", "")
    return StudioAccountCleanupRequestedEvent(
        event_id=event_id,
        timestamp=timestamp,
        user_id=coerce_outbox_int(decoded.get("user_id"), label="user_id"),
        after_task_id=(
            require_task_id(after_task_id, error_message="The Studio cleanup cursor is invalid.")
            if after_task_id != ""
            else ""
        ),
    )


def _follow_up(decoded: JSONDict, event_id: str, timestamp: float) -> Event:
    return StudioFollowUpUpscaleRequestedEvent(
        event_id=event_id,
        timestamp=timestamp,
        user_id=coerce_outbox_int(decoded.get("user_id"), label="user_id"),
        task_id=coerce_outbox_str(decoded.get("task_id"), label="task_id"),
        output_index=coerce_outbox_int(decoded.get("output_index"), label="output_index"),
    )


def _deletion(decoded: JSONDict, event_id: str, timestamp: float) -> Event:
    request_id = require_mutation_request_id(
        coerce_outbox_str(decoded.get("request_id"), label="request_id")
    )
    prefix, separator, step_text = event_id.rpartition(":")
    if (
        not separator
        or prefix != f"studio_deletion:{request_id}"
        or not step_text.isascii()
        or not step_text.isdecimal()
        or len(step_text) > 19
    ):
        raise ValidationError("The Studio deletion delivery step is invalid.")
    step = int(step_text)
    if str(step) != step_text:
        raise ValidationError("The Studio deletion delivery step is invalid.")
    return StudioDeletionRequestedEvent(
        event_id=event_id,
        timestamp=timestamp,
        user_id=require_strict_user_id(coerce_outbox_int(decoded.get("user_id"), label="user_id")),
        request_id=request_id,
        step=step,
    )


def _source_invalidations(decoded: JSONDict, event_id: str, timestamp: float) -> Event:
    return StudioDeletionInvalidationsRequestedEvent(
        event_id=event_id,
        timestamp=timestamp,
        user_id=require_strict_user_id(coerce_outbox_int(decoded.get("user_id"), label="user_id")),
        task_id=require_task_id(
            decoded.get("task_id"), error_message="The Studio source is invalid."
        ),
        after_task_id=(
            require_task_id(
                decoded.get("after_task_id"), error_message="The Studio source cursor is invalid."
            )
            if decoded.get("after_task_id") != ""
            else ""
        ),
    )


def _creations_changed(decoded: JSONDict, event_id: str, timestamp: float) -> Event:
    user_id = coerce_outbox_int(decoded.get("user_id"), label="user_id")
    task_ids = coerce_outbox_str_tuple(decoded.get("task_ids"), label="task_ids")
    if not task_ids:
        raise ValidationError("Studio creation invalidations require task identities.")
    return StudioCreationsChangedEvent(
        event_id=event_id,
        timestamp=timestamp,
        user_id=require_strict_user_id(user_id),
        task_ids=task_ids,
    )


STUDIO_OUTBOX_DECODERS: tuple[tuple[str, Callable[[JSONDict, str, float], Event]], ...] = (
    (STUDIO_ACCOUNT_CLEANUP_EVENT_TYPE, _account_cleanup),
    (STUDIO_FOLLOW_UP_EVENT_TYPE, _follow_up),
    (STUDIO_DELETION_EVENT_TYPE, _deletion),
    (STUDIO_DELETION_INVALIDATIONS_EVENT_TYPE, _source_invalidations),
    (STUDIO_CREATIONS_CHANGED_EVENT_TYPE, _creations_changed),
)
