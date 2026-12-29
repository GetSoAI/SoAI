"""SoAI - Scoped model-bound image byte allowances [backend/core/media/vision_encoded_allowance.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import hashlib
from collections import Counter
from dataclasses import dataclass

from core.errors.exceptions import PayloadTooLargeError, ValidationError
from core.media.image_source_constraints import require_complete_image_record
from core.serialization.base64_values import decode_base64_ascii
from core.serialization.sha256_hexdigest import is_canonical_sha256_hexdigest
from core.types.json import JSONDict, JSONValue
from core.validation.record_fields import require_int

__all__ = (
    "VisionEncodedAllowance",
    "decode_vision_encoded_allowances",
    "record_vision_encoded_allowance",
    "validate_vision_encoded_allowances",
)


def _prepared_digest(url: str) -> str:
    if not url.startswith("data:") or ";base64," not in url:
        raise ValidationError("Encoded image allowance requires inline image bytes.")
    data = decode_base64_ascii(
        url.partition(";base64,")[2],
        error_message="Encoded image allowance contains invalid base64 data.",
    )
    return hashlib.sha256(data).hexdigest()


@dataclass(frozen=True, slots=True)
class VisionEncodedAllowance:
    maximum_encoded_chars: int
    member_sha256: tuple[str, ...]

    @classmethod
    def from_urls(cls, urls: tuple[str, ...], maximum_encoded_chars: int) -> VisionEncodedAllowance:
        return cls(maximum_encoded_chars, tuple(_prepared_digest(url) for url in urls))

    def to_payload(self) -> JSONDict:
        return {
            "maximum_encoded_chars": self.maximum_encoded_chars,
            "member_sha256": list(self.member_sha256),
        }

    @classmethod
    def decode(cls, value: JSONValue) -> VisionEncodedAllowance:
        record = require_complete_image_record(
            value,
            frozenset({"maximum_encoded_chars", "member_sha256"}),
            "Vision encoded allowance",
        )
        maximum = require_int(
            record["maximum_encoded_chars"],
            label="maximum_encoded_chars",
            minimum=1,
            build_error=ValidationError,
        )
        members = record["member_sha256"]
        if (
            not isinstance(members, list)
            or not members
            or not all(
                isinstance(digest, str) and is_canonical_sha256_hexdigest(digest)
                for digest in members
            )
        ):
            raise ValidationError("Vision encoded allowance members are invalid.")
        return cls(maximum, tuple(digest for digest in members if isinstance(digest, str)))


def decode_vision_encoded_allowances(value: JSONValue) -> list[VisionEncodedAllowance]:
    if not isinstance(value, list):
        raise ValidationError("Vision encoded allowances must be an array.")
    return [VisionEncodedAllowance.decode(entry) for entry in value]


def record_vision_encoded_allowance(
    allowances: list[VisionEncodedAllowance], allowance: VisionEncodedAllowance
) -> None:
    if not allowance.member_sha256:
        return
    members = Counter(allowance.member_sha256)
    if any(
        existing.maximum_encoded_chars <= allowance.maximum_encoded_chars
        and members <= Counter(existing.member_sha256)
        for existing in allowances
    ):
        return
    allowances[:] = [
        existing
        for existing in allowances
        if not (
            allowance.maximum_encoded_chars <= existing.maximum_encoded_chars
            and Counter(existing.member_sha256) <= members
        )
    ]
    allowances.append(allowance)


def validate_vision_encoded_allowances(
    allowances: tuple[VisionEncodedAllowance, ...],
    original_urls: tuple[str, ...],
    replacements: dict[str, str],
) -> None:
    if not allowances:
        return
    unique_urls = tuple(dict.fromkeys(original_urls))
    digests = {url: _prepared_digest(url) for url in unique_urls}
    occurrences = Counter(digests[url] for url in original_urls)
    for allowance in allowances:
        members = Counter(allowance.member_sha256)
        if any(occurrences[digest] > count for digest, count in members.items()):
            raise ValidationError(
                "Image format adaptation cannot disambiguate repeated allowance members."
            )
        retained_chars = sum(
            len(replacements.get(url, url).partition(",")[2])
            for url in original_urls
            if digests[url] in members
        )
        if retained_chars > allowance.maximum_encoded_chars:
            raise PayloadTooLargeError(
                "The image format alternative exceeds its scoped encoded allowance."
            )
