"""SoAI - Translation workspace input and revision contracts [backend/core/translation/workspace.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from functools import cache
from os.path import dirname, join
from string import hexdigits

from core.errors.exceptions import ConflictError, StateError, ValidationError
from core.errors.payload import ErrorPublicPayload
from core.errors.public_projection import apply_public_error_payload
from core.filesystem.open_files import open_text
from core.serialization.json_parsing import parse_json_value
from core.translation.contracts import MAX_SOURCE_BYTES, utf8_size
from core.types.json import JSONDict, JSONValue
from core.validation.strings import require_bounded_trimmed_text

__all__ = (
    "WORKSPACE_ITEM_ID",
    "TranslationWorkspaceClaim",
    "TranslationWorkspaceDraft",
    "decode_workspace_revision",
    "get_translation_language_codes",
    "workspace_conflict",
)


@cache
def get_translation_language_codes() -> tuple[str, ...]:
    with open_text(join(dirname(__file__), "workspace_language_codes.json")) as handle:
        value = parse_json_value(handle.read(), field="Translation language catalog")
    if not isinstance(value, list):
        raise StateError("The translation language catalog is invalid.")
    codes = tuple(code for code in value if isinstance(code, str))
    if (
        len(codes) != len(value)
        or len(set(codes)) != len(codes)
        or "en" not in codes
        or "bh" in codes
    ):
        raise StateError("The translation language catalog is invalid.")
    return codes


WORKSPACE_ITEM_ID = "source"


@dataclass(frozen=True, slots=True)
class TranslationWorkspaceDraft:
    text: str
    source_language: str
    target_language: str
    model: str | None

    @classmethod
    def decode(cls, value: JSONDict, *, stored: bool = False) -> TranslationWorkspaceDraft:
        if set(value) != {"text", "source_language", "target_language", "model"}:
            raise ValidationError("The translation workspace has unsupported fields.")
        text, source, target, model = (
            value["text"],
            value["source_language"],
            value["target_language"],
            value["model"],
        )
        if (
            not isinstance(text, str)
            or "\x00" in text
            or utf8_size(text, field="Source text") > MAX_SOURCE_BYTES
        ):
            raise ValidationError("The source text exceeds its limit or contains invalid text.")
        if not isinstance(source, str) or not isinstance(target, str):
            raise ValidationError("Language selections must be text.")
        if model is not None:
            model = require_bounded_trimmed_text(
                model,
                type_message="The translation model must be text.",
                empty_message="Choose a translation model.",
                nul_message="The translation model is invalid.",
                max_length=1024,
                max_length_message="The translation model identity exceeds its limit.",
            )
            utf8_size(model, field="Translation model")
        draft = cls(text, source, target, model)
        draft.validate_languages(stored=stored)
        return draft

    def validate_languages(self, *, stored: bool = False) -> None:
        codes = get_translation_language_codes()
        if stored:
            codes = (*codes, "bh")
        if self.source_language != "auto" and self.source_language not in codes:
            raise ValidationError("Choose a supported source language.")
        if self.target_language not in codes:
            raise ValidationError("Choose a supported destination language.")

    def to_dict(self) -> JSONDict:
        return {
            "text": self.text,
            "source_language": self.source_language,
            "target_language": self.target_language,
            "model": self.model,
        }

    def translation_request(self) -> JSONDict:
        self.validate_languages()
        if self.model is None or not self.text.strip():
            raise ValidationError("Enter text and choose a translation model.")
        return {
            "type": "text",
            "source_language": self.source_language,
            "target_language": self.target_language,
            "model": self.model,
            "items": [{"id": WORKSPACE_ITEM_ID, "text": self.text}],
        }


@dataclass(frozen=True, slots=True)
class TranslationWorkspaceClaim:
    revision: str
    draft: TranslationWorkspaceDraft


def decode_workspace_revision(value: JSONValue) -> str | None:
    if value is None:
        return None
    if (
        not isinstance(value, str)
        or len(value) != 32
        or any(character not in hexdigits.lower() for character in value)
    ):
        raise ValidationError("The translation workspace revision is invalid.")
    return value


def workspace_conflict(*, busy: bool = False) -> ConflictError:
    code = "translation_workspace_busy" if busy else "translation_workspace_conflict"
    message = (
        "A translation is already running."
        if busy
        else "The saved translation workspace changed. Load the saved version and try again."
    )
    error = ConflictError(message)
    apply_public_error_payload(
        error, ErrorPublicPayload(code=code, message=message, http_status=409)
    )
    return error
