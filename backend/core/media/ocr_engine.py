"""SoAI - Managed Tesseract execution [backend/core/media/ocr_engine.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
from contextlib import ExitStack
from typing import TYPE_CHECKING

from PIL import Image, ImageOps, UnidentifiedImageError

from core.concurrency.joined_thread_call import run_joined_thread_call
from core.errors.exceptions import ProcessError, SoAITimeoutError, StateError, ValidationError
from core.files.temp_directory_scope import scoped_temp_directory
from core.filesystem.open_files import open_binary
from core.media.tesseract_data import require_tesseract_model
from core.security.public_text_redaction import sanitize_public_diagnostic_text
from core.system.async_process_capture import run_argv_capture_async
from core.system.subprocess_env import build_minimal_subprocess_env
from core.timing.constants import OCR_TIMEOUT_SEC

if TYPE_CHECKING:
    from collections.abc import Callable

    from core.concurrency.bounded_blocking import BoundedBlockingPool
    from core.concurrency.deadlines import MonotonicDeadline
    from core.system.commands import CommandResult

__all__ = ("ocr_tesseract",)

_TESSERACT_INPUT = "input.png"
_TESSERACT_SCRATCH_PREFIX = "soai-tesseract-"


def _tesseract_command(ocr_language: str) -> tuple[tuple[str, ...], dict[str, str]]:
    environment = os.environ.copy()
    executable = environment.get("SOAI_TESSERACT_CMD", "").strip()
    data_directory = environment.get("TESSDATA_PREFIX", "").strip()
    if not executable or not data_directory:
        raise StateError("Managed Tesseract runtime environment is not configured.")
    executable = os.path.abspath(executable)
    data_directory = os.path.abspath(data_directory)
    if not os.path.isfile(executable):
        raise StateError("Managed Tesseract executable is missing.")
    require_tesseract_model(data_directory, ocr_language)
    environment["TESSDATA_PREFIX"] = data_directory
    return (executable, _TESSERACT_INPUT, "stdout", "-l", ocr_language, "txt"), environment


def _write_tesseract_input(image: Image.Image, directory: str) -> None:
    with open_binary(os.path.join(directory, _TESSERACT_INPUT), mode="xb") as handle:
        if "A" in image.getbands():
            with (
                Image.new("RGB", image.size, "white") as background,
                image.getchannel("A") as alpha,
            ):
                background.paste(image, (0, 0), alpha)
                background.save(handle, format="PNG")
        else:
            image.save(handle, format="PNG")


def _normalize_integer_grayscale(image: Image.Image) -> Image.Image:
    with image.convert("I") as grayscale:
        minimum, maximum = grayscale.getextrema()
        if isinstance(minimum, tuple) or isinstance(maximum, tuple):
            raise StateError("OCR expected a single grayscale band.")
        if maximum == minimum:
            return grayscale.convert("L")
        scale = 255 / (maximum - minimum)
        with grayscale.point(lambda sample: (sample - minimum) * scale) as normalized:
            return normalized.convert("L")


def _read_tesseract_output(result: CommandResult) -> str:
    if result.timed_out:
        raise SoAITimeoutError("OCR timed out.")
    if result.startup_failure == "not_found":
        raise FileNotFoundError("Tesseract executable is missing.")
    if result.startup_failure == "permission_denied":
        raise PermissionError("Permission to start Tesseract was denied.")
    if result.startup_failure == "unavailable":
        raise OSError("Tesseract could not be started.")
    if result.return_code != 0:
        raise ProcessError(
            "Tesseract OCR failed.",
            operation="core.media.ocr_engine.tesseract",
            details={
                "return_code": result.return_code,
                "stderr": sanitize_public_diagnostic_text(result.stderr),
            },
        )
    return "\n".join(line.strip() for line in result.stdout.splitlines() if line.strip())


def _stage_input(
    source_path: str,
    ocr_language: str,
    directory: str,
    inspect_image: Callable[[Image.Image], None] | None,
    document_raster: bool,
    video_frame: bool,
) -> tuple[tuple[str, ...], dict[str, str]]:
    try:
        with ExitStack() as images:
            image: Image.Image = images.enter_context(Image.open(source_path))
            if inspect_image is not None:
                inspect_image(image)
            argv, environment = _tesseract_command(ocr_language)
            ImageOps.exif_transpose(image, in_place=True)
            if image.mode in {"I;16", "I;16B", "I;16L", "I"}:
                image = images.enter_context(_normalize_integer_grayscale(image))
            elif image.mode == "P" and "transparency" in image.info:
                image = images.enter_context(image.convert("RGBA"))
            elif image.mode not in {"L", "RGB", "RGBA", "LA"}:
                image = images.enter_context(image.convert("RGB"))
            if document_raster and "A" not in image.getbands():
                gray = images.enter_context(image.convert("L"))
                histogram = gray.histogram()
                if not (histogram[0] and histogram[-1]) and max(histogram) < sum(histogram):
                    image = images.enter_context(ImageOps.autocontrast(gray))
            _write_tesseract_input(image, directory)
    except Image.DecompressionBombError as error:
        raise ValidationError(
            "Image too large or suspiciously large (possible decompression bomb)"
        ) from error
    except UnidentifiedImageError as error:
        raise ValidationError("Unsupported or corrupted image file") from error
    if video_frame:
        environment = build_minimal_subprocess_env(
            {"TESSDATA_PREFIX": environment["TESSDATA_PREFIX"]}
        )
    return argv, environment


async def ocr_tesseract(
    source_path: str,
    ocr_language: str,
    *,
    deadline: MonotonicDeadline,
    pool: BoundedBlockingPool,
    inspect_image: Callable[[Image.Image], None] | None,
    document_raster: bool,
    video_frame: bool,
) -> str:
    async with scoped_temp_directory(
        directory=None, prefix=_TESSERACT_SCRATCH_PREFIX, operation_label="tesseract-ocr"
    ) as directory:
        argv, environment = await run_joined_thread_call(
            _stage_input,
            source_path,
            ocr_language,
            directory,
            inspect_image,
            document_raster,
            video_frame,
            task_name="tesseract-input",
            pool=pool,
            admission_deadline=deadline,
            retain_resources_until_complete=True,
            preserve_cancellation_requests=True,
        )
        if deadline.expired():
            raise SoAITimeoutError("OCR timed out.")
        result = await run_argv_capture_async(
            argv,
            cwd=directory,
            env=environment,
            timeout=None if document_raster or video_frame else OCR_TIMEOUT_SEC,
            deadline=deadline,
            errors="strict" if video_frame else "replace",
            preparation_pool=pool,
        )
        return _read_tesseract_output(result)
