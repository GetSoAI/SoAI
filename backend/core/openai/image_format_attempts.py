"""SoAI - Invocation-local image format attempt state [backend/core/openai/image_format_attempts.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from core.concurrency.joined_thread_call import run_joined_thread_call
from core.errors.exceptions import PayloadTooLargeError, ValidationError
from core.logging.trace import get_logger
from core.media.vision_encoded_allowance import validate_vision_encoded_allowances
from core.models.model_context import snapshot_model_context
from core.openai.image_format_compatibility import (
    capture_image_format_scope,
    read_image_format_choice,
    remember_image_format_requirement,
)
from core.openai.image_format_rejection import ImageFormatRejection, resolve_image_format_rejection
from core.openai.image_format_variants import (
    ImageFormatVariant,
    collect_inline_image_references,
    collect_inline_image_sources,
    prepare_image_format_variant,
)
from core.serialization.json import serialize_json_compact_stable_strict
from core.types.json_value import copy_json_dict

if TYPE_CHECKING:
    from core.concurrency.deadlines import MonotonicDeadline
    from core.concurrency.protocols import CancellationTokenProtocol
    from core.media.image_encoding import ImageEncodedFormat
    from core.media.vision_encoded_allowance import VisionEncodedAllowance
    from core.media.vision_image_policy import VisionImagePolicy
    from core.models.model_context import ModelContext
    from core.openai.image_format_compatibility import ImageFormatCompatibilityResources
    from core.openai.image_format_variants import InlineImageSource
    from core.types.json import JSONDict

__all__ = ("ImageFormatAttempts",)


LOGGER_NAME = "SoAI.core.openai.image_format_attempts"


@dataclass(slots=True)
class ImageFormatAttempts:
    resources: ImageFormatCompatibilityResources
    model_context: ModelContext
    sources: dict[str, InlineImageSource]
    deadline: MonotonicDeadline
    cancellation: CancellationTokenProtocol
    original_urls: tuple[str, ...] = ()
    encoded_allowances: tuple[VisionEncodedAllowance, ...] = ()
    variants: dict[tuple[str, str, str], ImageFormatVariant] = field(
        default_factory=dict[tuple[str, str, str], ImageFormatVariant]
    )
    replacements: dict[str, str] = field(default_factory=dict[str, str])
    rejected_formats: set[str] = field(default_factory=set[str])
    unavailable_formats: set[str] = field(default_factory=set[str])
    current_encoding: ImageEncodedFormat | None = None
    adaptations: int = 0
    decoder_alternative_used: bool = False
    scope: tuple[str, ...] | None = None
    tentative_scope: tuple[str, ...] | None = None
    tentative_encoding: ImageEncodedFormat | None = None

    @classmethod
    async def start(
        cls,
        resources: ImageFormatCompatibilityResources,
        model_context: ModelContext,
        payload: JSONDict,
        policies: tuple[VisionImagePolicy, ...],
        *,
        deadline: MonotonicDeadline,
        cancellation: CancellationTokenProtocol,
        encoded_allowances: tuple[VisionEncodedAllowance, ...] = (),
    ) -> ImageFormatAttempts:
        snapshot = snapshot_model_context(model_context)
        sources = await collect_inline_image_sources(
            payload, policies, resources.preparation, deadline
        )
        if sources:
            get_logger(LOGGER_NAME).debug(
                "Inline image authority matched: images=%s prepared_images=%s policies=%s",
                len(sources),
                sum(bool(source.policies) for source in sources.values()),
                len(policies),
            )
        return cls(
            resources,
            snapshot,
            sources,
            deadline,
            cancellation,
            tuple(
                reference.url
                for reference in collect_inline_image_references(payload)
                if reference.url in sources
            ),
            encoded_allowances,
        )

    def _scope(self, endpoint: str) -> tuple[str, ...] | None:
        return capture_image_format_scope(
            self.resources,
            self.model_context,
            endpoint=endpoint,
            encoding_policy=serialize_json_compact_stable_strict(
                {
                    "encodings": sorted(
                        {source.encoding_identity for source in self.sources.values()}
                    ),
                    "encoded_allowances": sorted(
                        [
                            [allowance.maximum_encoded_chars, len(allowance.member_sha256)]
                            for allowance in self.encoded_allowances
                        ]
                    ),
                }
            ),
        )

    async def apply(self, payload: JSONDict, *, endpoint: str) -> JSONDict:
        if not self.sources:
            return payload
        self.scope = self._scope(endpoint)
        if self.current_encoding is None and all(
            source.policies for source in self.sources.values()
        ):
            remembered = await read_image_format_choice(
                self.resources, self.model_context, self.scope
            )
            already_permitted = all(
                source.content_type == remembered for source in self.sources.values()
            )
            if remembered in ("image/png", "image/jpeg") and not already_permitted:
                unavailable: ValidationError | PayloadTooLargeError | None = None
                for encoding in ("image/png", "image/jpeg"):
                    if encoding == "image/png" and remembered == "image/jpeg":
                        continue
                    try:
                        if await self._prepare_encoding(encoding):
                            break
                    except (ValidationError, PayloadTooLargeError) as exception:
                        self.unavailable_formats.add(encoding)
                        unavailable = exception
                else:
                    if unavailable is not None:
                        raise unavailable
                    raise ValidationError(
                        "No remembered compatible image encoding fits its accepted controls."
                    )
        self.scope = self._scope(endpoint)
        if not self.replacements:
            return payload
        rewritten = copy_json_dict(payload)
        for reference in collect_inline_image_references(rewritten):
            replacement = self.replacements.get(reference.url)
            if replacement is not None:
                reference.container[reference.key] = replacement
        return rewritten

    async def _prepare_encoding(self, encoding: ImageEncodedFormat) -> bool:
        if encoding in self.unavailable_formats:
            return False
        replacements: dict[str, str] = {}
        for original_url, source in self.sources.items():
            if source.content_type == encoding:
                continue
            if encoding == "image/png" and self.current_encoding == "image/jpeg":
                return False
            if not source.permits(encoding):
                return False
            variant = await prepare_image_format_variant(
                source,
                encoding,
                resources=self.resources.preparation,
                deadline=self.deadline,
                variants=self.variants,
                cancellation=self.cancellation,
            )
            replacements[original_url] = variant.url
        if not replacements:
            return False
        if self.encoded_allowances:
            await run_joined_thread_call(
                validate_vision_encoded_allowances,
                self.encoded_allowances,
                self.original_urls,
                replacements,
                task_name="image-alternative-allowances",
                pool=self.resources.preparation.pool,
                admission_deadline=self.deadline,
                retain_resources_until_complete=True,
                preserve_cancellation_requests=True,
            )
        self.replacements = replacements
        self.current_encoding = encoding
        return True

    async def adopt_alternate(self, exception: Exception, *, accepted: bool) -> bool:
        rejection = resolve_image_format_rejection(exception)
        if accepted or rejection is None or not self.sources or self.adaptations >= 2:
            return False
        if rejection is ImageFormatRejection.DECODER_REJECTION:
            if self.decoder_alternative_used or not all(
                source.policies for source in self.sources.values()
            ):
                return False
        current = (
            {self.current_encoding}
            if self.current_encoding is not None
            else {source.content_type for source in self.sources.values()}
        )
        if len(current) == 1:
            self.rejected_formats.update(encoding for encoding in current if encoding is not None)
        for encoding in ("image/png", "image/jpeg"):
            if encoding in self.rejected_formats:
                continue
            try:
                prepared = await self._prepare_encoding(encoding)
            except (ValidationError, PayloadTooLargeError):
                self.unavailable_formats.add(encoding)
                continue
            if prepared:
                self.adaptations += 1
                self.decoder_alternative_used = (
                    self.decoder_alternative_used
                    or rejection is ImageFormatRejection.DECODER_REJECTION
                )
                self.tentative_scope = self.scope
                self.tentative_encoding = encoding
                return True
        return False

    async def record_success(self) -> None:
        skipped_lossless_alternative = (
            self.tentative_encoding == "image/jpeg" and "image/png" in self.unavailable_formats
        )
        if (
            self.tentative_encoding is not None
            and self.scope == self.tentative_scope
            and not skipped_lossless_alternative
        ):
            await remember_image_format_requirement(
                self.resources, self.model_context, self.tentative_scope, self.tentative_encoding
            )
        self.tentative_encoding = None

    def close(self) -> None:
        self.variants.clear()
        self.replacements.clear()
        self.sources.clear()
        self.original_urls = ()
