"""SoAI - Invocation-local inline image encoding variants [backend/core/openai/image_format_variants.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from PIL import Image

from core.concurrency.deadlines import deadline_after
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.errors.exceptions import PayloadTooLargeError, ValidationError
from core.files.inline_image_payload import MAX_INLINE_IMAGE_BASE64_CHARS
from core.files.inline_image_preparation import DEFAULT_PROMPT_RELAY_IMAGE_MAX_SOURCE_BYTES
from core.media.vision_image_contracts import VisionPreparationOptions
from core.media.vision_preparation_async import prepare_vision_image_async
from core.serialization.base64_values import decode_base64_ascii, encode_base64_ascii
from core.serialization.json import serialize_json_compact_stable_strict
from core.types.json import JSONDict, JSONValue

if TYPE_CHECKING:
    from core.concurrency.deadlines import MonotonicDeadline
    from core.concurrency.protocols import CancellationTokenProtocol
    from core.media.image_encoding import ImageEncodedFormat
    from core.media.vision_image_policy import VisionImagePolicy
    from core.media.vision_preparation_async import VisionPreparationResources

__all__ = (
    "InlineImageSource",
    "InlineImageReference",
    "ImageFormatVariant",
    "collect_inline_image_references",
    "collect_inline_image_sources",
    "prepare_image_format_variant",
)


@dataclass(frozen=True, slots=True)
class InlineImageReference:
    container: JSONDict
    key: str
    url: str


@dataclass(frozen=True, slots=True)
class InlineImageSource:
    url: str
    content_type: Literal["image/webp", "image/png", "image/jpeg"]
    policies: tuple[VisionImagePolicy, ...]

    @property
    def encoding_identity(self) -> str:
        return serialize_json_compact_stable_strict(
            {
                "source_format": self.content_type,
                "policies": sorted({policy.encoding_identity for policy in self.policies}),
            }
        )

    def permits(self, encoding: str) -> bool:
        return encoding in ("image/png", "image/jpeg") and all(
            encoding in policy.formats for policy in self.policies
        )


@dataclass(frozen=True, slots=True)
class ImageFormatVariant:
    url: str
    source_content_type: str
    width: int
    height: int


def _reference(part: JSONValue) -> InlineImageReference | None:
    if not isinstance(part, dict):
        return None
    if part.get("type") == "input_image" and isinstance(part.get("image_url"), str):
        url = part["image_url"]
        if isinstance(url, str):
            return InlineImageReference(part, "image_url", url)
    if part.get("type") == "image_url":
        image = part.get("image_url")
        url = image.get("url") if isinstance(image, dict) else None
        if isinstance(image, dict) and isinstance(url, str):
            return InlineImageReference(image, "url", url)
    return None


def collect_inline_image_references(payload: JSONDict) -> list[InlineImageReference]:
    references: list[InlineImageReference] = []
    for key in ("messages", "input"):
        messages = payload.get(key)
        if not isinstance(messages, list):
            continue
        for message in messages:
            if (reference := _reference(message)) is not None:
                references.append(reference)
            if not isinstance(message, dict):
                continue
            content = message.get("content")
            if isinstance(content, list):
                for part in content:
                    if (reference := _reference(part)) is not None:
                        references.append(reference)
    return references


def _content_type(url: str) -> ImageEncodedFormat | None:
    header, separator, _ = url.partition(",")
    fields = header.lower().split(";")
    if not separator or fields[-1] != "base64":
        return None
    if fields[0] == "data:image/webp":
        return "image/webp"
    if fields[0] == "data:image/png":
        return "image/png"
    if fields[0] == "data:image/jpeg":
        return "image/jpeg"
    return None


def _decode_source(url: str) -> tuple[bytes, str]:
    encoded = url.partition(",")[2]
    if len(encoded) > MAX_INLINE_IMAGE_BASE64_CHARS:
        raise PayloadTooLargeError(
            "The image format alternative exceeds its bounded source allowance."
        )
    data = decode_base64_ascii(
        encoded, error_message="The inline image contains invalid base64 data."
    )
    return data, hashlib.sha256(data).hexdigest()


def _source_digest(url: str) -> str:
    return _decode_source(url)[1]


async def collect_inline_image_sources(
    payload: JSONDict,
    policies: tuple[VisionImagePolicy, ...],
    resources: VisionPreparationResources,
    deadline: MonotonicDeadline,
) -> dict[str, InlineImageSource]:
    sources: dict[str, InlineImageSource] = {}
    for reference in collect_inline_image_references(payload):
        mime = _content_type(reference.url)
        if mime is None or reference.url in sources:
            continue
        matched: tuple[VisionImagePolicy, ...] = ()
        if policies:
            try:
                digest = await run_joined_thread_call(
                    _source_digest,
                    reference.url,
                    task_name="image-policy-identity",
                    pool=resources.pool,
                    admission_deadline=deadline,
                    retain_resources_until_complete=True,
                    preserve_cancellation_requests=True,
                )
            except (ValidationError, PayloadTooLargeError):
                digest = ""
            matched = tuple(
                policy
                for policy in policies
                if policy.prepared_sha256 == digest and policy.content_type == mime
            )
        sources[reference.url] = InlineImageSource(reference.url, mime, matched)
    return sources


async def prepare_image_format_variant(
    source: InlineImageSource,
    encoding: ImageEncodedFormat,
    *,
    resources: VisionPreparationResources,
    deadline: MonotonicDeadline,
    variants: dict[tuple[str, str, str], ImageFormatVariant],
    cancellation: CancellationTokenProtocol,
) -> ImageFormatVariant:
    deadline = min(deadline, deadline_after(30), key=lambda limit: limit.deadline_monotonic)
    if not source.permits(encoding):
        raise ValidationError("The image encoding is outside its accepted preparation policy.")
    data, digest = await run_joined_thread_call(
        _decode_source,
        source.url,
        task_name="image-variant-source",
        pool=resources.pool,
        admission_deadline=deadline,
        retain_resources_until_complete=True,
        preserve_cancellation_requests=True,
    )
    key = digest, encoding, source.encoding_identity
    cached = variants.get(key)
    if cached is not None:
        if cached.source_content_type != source.content_type:
            raise ValidationError("The image data URL MIME differs from its verified content.")
        return cached
    qualities = {policy.jpeg_quality for policy in source.policies}
    if encoding == "image/jpeg" and len(qualities) > 1:
        raise ValidationError(
            "The identical image has conflicting accepted JPEG quality controls. Use one explicit image preparation policy."
        )
    source_pixels = Image.MAX_IMAGE_PIXELS
    if source_pixels is None or source_pixels <= 0:
        raise ValidationError("The image decoder source pixel limit is unavailable.")
    options = VisionPreparationOptions(
        formats=(encoding,),
        animation_policy="reject",
        maximum_source_bytes=min(
            (policy.maximum_source_bytes for policy in source.policies),
            default=DEFAULT_PROMPT_RELAY_IMAGE_MAX_SOURCE_BYTES,
        ),
        maximum_encoded_chars=min(
            (policy.maximum_encoded_chars for policy in source.policies),
            default=MAX_INLINE_IMAGE_BASE64_CHARS,
        ),
        maximum_pixels=min(
            (policy.maximum_pixels for policy in source.policies), default=source_pixels
        ),
        jpeg_quality=next(iter(qualities)) if qualities else 90,
    )
    prepared = await prepare_vision_image_async(
        data,
        options,
        resources=resources,
        cancellation=cancellation,
        deadline=deadline,
    )
    primary = prepared.frames[0]
    if (
        prepared.source_content_type != source.content_type
        or primary.geometry != prepared.source_geometry
        or prepared.source_orientation in (5, 6, 7, 8)
    ):
        raise ValidationError(
            "Image format adaptation cannot change source dimensions or MIME identity."
        )
    if any(
        (policy.width, policy.height) != (primary.geometry.width, primary.geometry.height)
        for policy in source.policies
    ):
        raise ValidationError("The accepted image geometry differs from its verified content.")
    encoded = await run_joined_thread_call(
        encode_base64_ascii,
        primary.data,
        task_name="image-variant-base64",
        pool=resources.pool,
        admission_deadline=deadline,
        retain_resources_until_complete=True,
        preserve_cancellation_requests=True,
    )
    variant = ImageFormatVariant(
        f"data:{primary.content_type};base64,{encoded}",
        source.content_type,
        primary.geometry.width,
        primary.geometry.height,
    )
    variants[key] = variant
    return variant
