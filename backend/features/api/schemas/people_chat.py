"""SoAI - People WebUI mutation envelopes [backend/features/api/schemas/people_chat.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import Literal

from pydantic import Field, StrictBool, StrictInt, StrictStr

from core.conversations.conversation_draft_content_validation import CHAT_COMPOSER_TEXT_MAX_LENGTH
from core.meta.soai_v1 import SoAIV1StrictModel
from core.people_chat.uploads import PEOPLE_FILE_LIMIT
from core.validation.javascript_integer import JAVASCRIPT_SAFE_INTEGER_MAX


class PeopleMutation(SoAIV1StrictModel):
    boot_id: StrictStr = Field(min_length=1, max_length=64)


class RevisionMutation(PeopleMutation):
    revision: StrictInt = Field(ge=0, le=JAVASCRIPT_SAFE_INTEGER_MAX)


class RemoveThread(RevisionMutation):
    draft_revision: StrictInt = Field(ge=0, le=JAVASCRIPT_SAFE_INTEGER_MAX)
    staged_ids: list[StrictStr] = Field(max_length=PEOPLE_FILE_LIMIT * 2)


class SaveDraft(RevisionMutation):
    body: StrictStr = Field(max_length=CHAT_COMPOSER_TEXT_MAX_LENGTH)
    files: list[StrictStr] = Field(max_length=PEOPLE_FILE_LIMIT)


class SendMessage(PeopleMutation):
    request_id: StrictStr
    draft_revision: StrictInt = Field(ge=1, le=JAVASCRIPT_SAFE_INTEGER_MAX)


class UpdateMember(RevisionMutation):
    title: StrictStr | None = Field(max_length=250)
    color: Literal["red", "yellow", "purple", "green", "blue"] | None
    favorite: StrictBool
    archived: StrictBool


class ReadThread(PeopleMutation):
    position: StrictInt = Field(ge=1, le=JAVASCRIPT_SAFE_INTEGER_MAX)


__all__ = (
    "PeopleMutation",
    "RevisionMutation",
    "SaveDraft",
    "RemoveThread",
    "SendMessage",
    "UpdateMember",
    "ReadThread",
)
