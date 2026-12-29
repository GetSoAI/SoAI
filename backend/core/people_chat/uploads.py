"""SoAI - Private upload receipts and file grants [backend/core/people_chat/uploads.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from core.errors.exceptions import ValidationError
from core.mutations.identifiers import require_mutation_request_id
from core.serialization.json import serialize_json_compact_stable_strict
from core.serialization.sha256_hexdigest import is_canonical_sha256_hexdigest

PEOPLE_FILE_LIMIT = 16


@dataclass(frozen=True, slots=True)
class UploadIntent:
    thread_id: str
    request_id: str
    boot_id: str
    maximum_bytes: int

    def __post_init__(self) -> None:
        require_mutation_request_id(self.request_id)


@dataclass(frozen=True, slots=True)
class UploadContent:
    name: str
    size: int
    digest: str

    def __post_init__(self) -> None:
        if not self.name or self.size < 0 or not is_canonical_sha256_hexdigest(self.digest):
            raise ValidationError("Invalid upload metadata.")

    @property
    def binding(self) -> str:
        encoded = serialize_json_compact_stable_strict([self.name, self.size, self.digest])
        return hashlib.sha256(encoded.encode()).hexdigest()


@dataclass(frozen=True, slots=True)
class PeopleGrant:
    attachment_id: str
    content: UploadContent
    boot_id: str
    position: int | None


__all__ = ("PEOPLE_FILE_LIMIT", "UploadIntent", "UploadContent", "PeopleGrant")
