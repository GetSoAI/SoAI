"""SoAI - Bounded Pillow image encoding [backend/core/media/image_encoding.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import io
import math
from collections.abc import Generator
from contextlib import AbstractContextManager, ExitStack, contextmanager, nullcontext
from dataclasses import dataclass
from importlib.resources import files
from typing import TYPE_CHECKING, Literal

from PIL import ImageCms
from PIL.JpegImagePlugin import JpegImageFile

from core.concurrency.cancellation import check_cancellation_deadline
from core.errors.exceptions import StateError, ValidationError
from core.files.image_inspection import read_png_sample_depth
from core.media.image_container_chunks import PNG_COLOR_CHUNKS, iter_image_container_chunks
from core.media.image_gaussian_noise import reduce_high_depth_grayscale
from core.media.image_lanczos_resampling import canonical_resampling_image, has_high_depth_grayscale

if TYPE_CHECKING:
    from PIL.Image import Image

    from core.concurrency.deadlines import MonotonicDeadline
    from core.concurrency.protocols import CancellationTokenProtocol
    from core.files.image_inspection import InspectedImage

    type ImageEncodedFormat = Literal["image/png", "image/jpeg", "image/webp"]

__all__ = (
    "EncodedImageConversion",
    "ImageConversionFormatError",
    "has_multichannel_16_bit_png",
    "image_conversion_discards_metadata",
    "require_image_conversion_precision",
    "prepare_image_encoding_pixels",
    "read_image_exif",
    "read_image_icc_profile",
)


_OPERATION = "image-conversion"
_SRGB_CHROMATICITY = (31270, 32900, 64000, 33000, 30000, 60000, 15000, 6000)
_SRGB_CICP = b"\x01\x0d\x00\x01"
_PNG_IMAGE_CHUNKS = frozenset({b"IHDR", b"PLTE", b"IDAT", b"IEND", b"tRNS", b"eXIf", b"iCCP"})
_WEBP_PRESERVED_INFO = frozenset(
    {"background", "duration", "exif", "icc_profile", "loop", "timestamp"}
)


@dataclass(frozen=True, slots=True)
class EncodedImageConversion:
    payload: bytes
    metadata_changed: bool


def read_image_exif(image: Image) -> bytes:
    exif = image.info.get("exif")
    return exif if isinstance(exif, bytes) else b""


def read_image_icc_profile(image: Image) -> bytes | None:
    profile = image.info.get("icc_profile")
    return profile if isinstance(profile, bytes) and profile else None


def image_conversion_discards_metadata(
    data: bytes,
    inspected: InspectedImage,
    target: ImageEncodedFormat,
    cancellation: CancellationTokenProtocol,
    deadline: MonotonicDeadline,
) -> bool:
    if inspected.has_alpha and target == "image/jpeg":
        return True
    if inspected.content_type == "image/jpeg" and isinstance(
        image := inspected.image, JpegImageFile
    ):
        return any(
            not (
                (
                    segment == "APP0"
                    and content.startswith(b"JFIF\0")
                    and not any(content[7:8] + content[12:14])
                    and content[8:10] == content[10:12]
                )
                or (segment == "APP1" and content.startswith(b"Exif\0\0"))
                or (segment == "APP2" and content.startswith(b"ICC_PROFILE\0"))
                or (segment == "APP14" and content.startswith(b"Adobe"))
            )
            for segment, content in image.applist
        )
    if inspected.content_type == "image/webp":
        return any(key not in _WEBP_PRESERVED_INFO for key in inspected.image.info)
    preserved = _PNG_IMAGE_CHUNKS
    if target == "image/png":
        preserved = preserved.union(tag for tag, _ in PNG_COLOR_CHUNKS)
    for index, (tag, _, _, _, _) in enumerate(iter_image_container_chunks(data, webp=False)):
        if index % 256 == 0:
            check_cancellation_deadline(cancellation.thread_event, deadline, operation=_OPERATION)
        if tag not in preserved:
            return True
    return False


class ImageConversionFormatError(ValidationError):
    __slots__ = ()


class ImageColorProfileError(ImageConversionFormatError):
    __slots__ = ()


def has_multichannel_16_bit_png(data: bytes, source_type: str | None) -> bool:
    return (
        source_type == "image/png"
        and read_png_sample_depth(data) == 16
        and data[25:26] in (b"\x02", b"\x04", b"\x06")
    )


def require_image_conversion_precision(
    data: bytes,
    image: Image,
    source_type: str | None,
    target_type: ImageEncodedFormat,
) -> None:
    if has_multichannel_16_bit_png(data, source_type):
        if target_type == "image/png":
            raise ImageConversionFormatError("PNG conversion cannot preserve 16-bit color samples.")
        if image.mode == "RGB" and isinstance(image.info.get("transparency"), tuple):
            raise ImageConversionFormatError(
                "Image conversion cannot preserve the 16-bit transparency key."
            )


def _read_srgb_profile() -> bytes:
    try:
        return files("core.media").joinpath("srgb.icc").read_bytes()
    except OSError as error:
        raise StateError("The packaged sRGB color profile is unavailable.") from error


@contextmanager
def _convert_to_srgb(
    image: Image,
    profile: bytes,
    cancellation: CancellationTokenProtocol,
    deadline: MonotonicDeadline,
) -> Generator[Image]:
    with ExitStack() as resources:
        source = resources.enter_context(io.BytesIO(profile))
        try:
            destination_profile = ImageCms.ImageCmsProfile(
                resources.enter_context(io.BytesIO(_read_srgb_profile()))
            )
        except (ImageCms.PyCMSError, OSError, ValueError) as error:
            raise StateError(
                "The packaged sRGB color profile is unavailable or invalid."
            ) from error
        grayscale = image.mode != "CMYK"
        pixels = image
        if grayscale and image.mode in {"1", "I", "I;16N"}:
            pixels = resources.enter_context(
                canonical_resampling_image(image, has_alpha=False)
                if has_high_depth_grayscale(image)
                else image.convert("L")
            )
        try:
            transform = ImageCms.ImageCmsTransform(
                ImageCms.ImageCmsProfile(source),
                destination_profile,
                pixels.mode,
                "RGB",
            )
            converted = resources.enter_context(pixels.point(transform))
        except (ImageCms.PyCMSError, OSError, ValueError) as error:
            if isinstance(error, TimeoutError):
                raise
            raise ImageColorProfileError(
                "The embedded color profile could not be converted to sRGB."
            ) from error
        if grayscale:
            color_key = image.info.get("transparency")
            if "A" in image.getbands():
                with image.getchannel("A") as alpha:
                    converted.putalpha(alpha)
            elif isinstance(color_key, int):
                with (
                    (
                        reduce_high_depth_grayscale(
                            image, color_key, cancellation, deadline, _OPERATION
                        )
                        if has_high_depth_grayscale(image)
                        else image.convert("RGBA")
                    ) as alpha_source,
                    alpha_source.getchannel("A") as alpha,
                ):
                    converted.putalpha(alpha)
        if exif := read_image_exif(image):
            converted.info["exif"] = exif
        yield converted


def _png_gamma(declarations: dict[bytes, bytes], profile: bytes | None) -> int:
    if (profile is not None and profile[36:40] == b"acsp") or b"sRGB" in declarations:
        return 0
    chromaticity = declarations.get(b"cHRM")
    if chromaticity is not None and any(
        abs(int.from_bytes(chromaticity[offset : offset + 4], "big") - expected) > 1
        for offset, expected in zip(range(0, 32, 4), _SRGB_CHROMATICITY, strict=True)
    ):
        raise ImageColorProfileError("Conversion does not support these PNG chromaticities.")
    return int.from_bytes(declarations.get(b"gAMA", b""), "big")


def _srgb_sample(sample: int, gamma: int, source_maximum: int) -> int:
    linear = math.pow(sample / source_maximum, 100_000 / gamma)
    encoded = 12.92 * linear if linear <= 0.0031308 else 1.055 * math.pow(linear, 1 / 2.4) - 0.055
    return round(encoded * 255)


@contextmanager
def _normalize_png_gamma(
    image: Image, gamma: int, cancellation: CancellationTokenProtocol, deadline: MonotonicDeadline
) -> Generator[Image]:
    with ExitStack() as resources:
        color_key = image.info.get("transparency")
        pixels = image
        high_depth = has_high_depth_grayscale(image)
        if high_depth:
            sample_table = (
                [_srgb_sample(sample, gamma, 65535) for sample in range(65536)] if gamma else None
            )
            pixels = resources.enter_context(
                reduce_high_depth_grayscale(
                    image,
                    color_key if isinstance(color_key, int) else None,
                    cancellation,
                    deadline,
                    _OPERATION,
                    sample_table=sample_table,
                )
            )
        has_alpha = "A" in pixels.getbands() or "transparency" in pixels.info
        mode = "RGBA" if has_alpha else "RGB"
        if pixels.mode != mode or not gamma:
            pixels = resources.enter_context(pixels.convert(mode))
        if gamma and not high_depth:
            table = [_srgb_sample(sample, gamma, 255) for sample in range(256)] * 3
            if has_alpha:
                table.extend(range(256))
            pixels = resources.enter_context(pixels.point(table))
        pixels.info.pop("transparency", None)
        pixels.info["icc_profile"] = _read_srgb_profile()
        check_cancellation_deadline(cancellation.thread_event, deadline, operation=_OPERATION)
        yield pixels


def prepare_image_encoding_pixels(
    image: Image,
    content_type: ImageEncodedFormat,
    cancellation: CancellationTokenProtocol,
    deadline: MonotonicDeadline,
    *,
    resampling: bool = False,
    png_color_chunks: tuple[tuple[bytes, bytes], ...] = (),
) -> AbstractContextManager[Image]:
    check_cancellation_deadline(cancellation.thread_event, deadline, operation=_OPERATION)
    high_depth = has_high_depth_grayscale(image)
    color_key = image.info.get("transparency")
    profile = read_image_icc_profile(image)
    expands_gray_profile = (
        profile is not None
        and profile[16:20] == b"GRAY"
        and _grayscale_expands_to_rgb(image, content_type, resampling=resampling)
    )
    if png_color_chunks and (content_type != "image/png" or expands_gray_profile):
        declarations = dict(png_color_chunks)
        if (cicp := declarations.get(b"cICP")) is not None:
            if cicp != _SRGB_CICP:
                raise ImageColorProfileError(
                    "Conversion does not support this PNG cICP color space."
                )
            if profile is not None:
                return _normalize_png_gamma(image, 0, cancellation, deadline)
        elif gamma := _png_gamma(declarations, profile):
            return _normalize_png_gamma(image, gamma, cancellation, deadline)
    if profile is not None and (
        expands_gray_profile
        or (image.mode == "CMYK" and (resampling or content_type != "image/jpeg"))
    ):
        return _convert_to_srgb(image, profile, cancellation, deadline)
    if high_depth and (resampling or content_type != "image/png"):
        if isinstance(color_key, int):
            return reduce_high_depth_grayscale(image, color_key, cancellation, deadline, _OPERATION)
        if not resampling:
            return canonical_resampling_image(image, has_alpha=False)
    return nullcontext(image)


def _grayscale_expands_to_rgb(
    image: Image, content_type: ImageEncodedFormat, *, resampling: bool
) -> bool:
    high_depth = has_high_depth_grayscale(image)
    if not high_depth and image.mode not in {"1", "L", "LA"}:
        return False
    has_color_key = image.info.get("transparency") is not None
    return (
        content_type == "image/webp"
        or (resampling and (not high_depth or has_color_key))
        or (content_type == "image/jpeg" and (image.mode in {"1", "LA"} or has_color_key))
    )
