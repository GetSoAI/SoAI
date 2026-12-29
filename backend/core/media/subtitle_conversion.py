"""SoAI - Bounded SRT and WebVTT conversion [backend/core/media/subtitle_conversion.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import partial
from html import escape, unescape
from typing import TYPE_CHECKING, Literal

from core.errors.exceptions import PayloadTooLargeError
from core.files.content_errors import (
    build_conversion_consent_error,
    build_conversion_validation_error,
)
from core.files.conversion_source import convert_staged_descriptor
from core.filesystem.open_files import open_binary
from core.validation.strict_numbers import (
    require_non_negative_int_strict,
    require_positive_int_strict,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from contextlib import AbstractAsyncContextManager

    from core.concurrency.deadlines import MonotonicDeadline
    from core.concurrency.protocols import CancellationTokenProtocol
    from core.files.conversion_staging import (
        ConversionResources,
        ConversionStageWriter,
        ConvertedFile,
    )

    type SubtitleFormat = Literal["srt", "vtt"]

__all__ = (
    "SubtitleConversionLimits",
    "convert_subtitles",
    "subtitle_content_type",
    "validate_encoded_subtitles",
)

_OPERATION = "subtitle conversion"
_TIMESTAMP = r"(?:(?P<hours>[0-9]{2,6}):)?(?P<minutes>[0-5][0-9]):(?P<seconds>[0-5][0-9])(?P<separator>[.,])(?P<fraction>[0-9]{3})"
_CUE_MARKUP = r"</?(?:[A-Za-z][^<>]*|[0-9][0-9:.]*)>"
_SHARED_TAG = r"</?(?:b|i|u)>"
_VTT_ONLY_TAG = r"<(?:/?(?:c(?:\.[^ >]+)*|v|lang|ruby|rt)|v [^<>]+|lang [^<>]+|[0-9:.]+)>"
_SRT_FONT_TAG = r"</font>|<font [^<>]+>"


@dataclass(frozen=True, slots=True)
class SubtitleConversionLimits:
    input_bytes: int
    output_bytes: int
    cues: int

    def __post_init__(self) -> None:
        for limit in (self.input_bytes, self.output_bytes, self.cues):
            require_positive_int_strict(limit, error_message="Subtitle limits must be positive.")


@dataclass(frozen=True, slots=True)
class _Cue:
    identifier: str
    start_ms: int
    end_ms: int
    text: tuple[str, ...]
    changed: bool


def _read_timestamp(value: str, subtitle_format: SubtitleFormat, cue_number: int) -> int:
    parts = re.fullmatch(_TIMESTAMP, value)
    if parts is None:
        raise build_conversion_validation_error(
            f"Subtitle cue {cue_number} has an invalid timestamp."
        )
    separator = "," if subtitle_format == "srt" else "."
    if parts["separator"] != separator or (subtitle_format == "srt" and parts["hours"] is None):
        raise build_conversion_validation_error(
            f"Subtitle cue {cue_number} has an invalid timestamp."
        )
    hours = int(parts["hours"] or 0)
    return ((hours * 60 + int(parts["minutes"])) * 60 + int(parts["seconds"])) * 1000 + int(
        parts["fraction"]
    )


def _write_timestamp(value: int, target_format: SubtitleFormat) -> str:
    seconds, fraction = divmod(value, 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    separator = "," if target_format == "srt" else "."
    return f"{hours:02}:{minutes:02}:{seconds:02}{separator}{fraction:03}"


def _subtitle_blocks(lines: Iterator[str]) -> Iterator[tuple[str, ...]]:
    block: list[str] = []
    for line in lines:
        if line.strip(" \t"):
            block.append(line)
        elif block:
            yield tuple(block)
            block.clear()
    if block:
        yield tuple(block)


def _cue_text(
    lines: tuple[str, ...], source_format: SubtitleFormat, allow_metadata_loss: bool
) -> tuple[tuple[str, ...], bool]:
    changed = False

    def convert_markup(match: re.Match[str]) -> str:
        nonlocal changed
        tag = match.group()
        if re.fullmatch(_SHARED_TAG, tag):
            return tag
        recognized = _SRT_FONT_TAG if source_format == "srt" else _VTT_ONLY_TAG
        if not re.fullmatch(recognized, tag):
            raise build_conversion_validation_error("The subtitle contains unsupported markup.")
        if not allow_metadata_loss:
            raise build_conversion_consent_error(
                "The subtitle contains markup the target cannot preserve."
            )
        changed = True
        return ""

    return tuple(re.sub(_CUE_MARKUP, convert_markup, line) for line in lines), changed


def _parse_cue(
    block: tuple[str, ...],
    cue_number: int,
    source_format: SubtitleFormat,
    allow_metadata_loss: bool,
) -> _Cue:
    identifier = ""
    timing_index = 0
    if source_format == "srt" or "-->" not in block[0]:
        identifier = block[0]
        timing_index = 1
    if len(block) <= timing_index:
        raise build_conversion_validation_error(f"Subtitle cue {cue_number} has no timing line.")
    start, arrow, trailer = block[timing_index].partition("-->")
    end = trailer.split()
    if not arrow or not end:
        raise build_conversion_validation_error(
            f"Subtitle cue {cue_number} has no valid timing separator."
        )
    start_ms = _read_timestamp(start.strip(), source_format, cue_number)
    end_ms = _read_timestamp(end[0], source_format, cue_number)
    if end_ms <= start_ms:
        raise build_conversion_validation_error(
            f"Subtitle cue {cue_number} ends before or at its start."
        )
    numeric_identifier = bool(re.fullmatch(r"[0-9]{1,10}", identifier))
    if source_format == "srt" and (not numeric_identifier or len(end) != 1):
        raise build_conversion_validation_error(
            f"Subtitle cue {cue_number} has an invalid identifier or timing line."
        )
    changed = len(end) > 1 or bool(identifier and not numeric_identifier)
    if changed and not allow_metadata_loss:
        raise build_conversion_consent_error(
            "The target cannot preserve the subtitle cue identifiers or positioning."
        )
    if source_format == "vtt" and not numeric_identifier:
        identifier = str(cue_number)
    text, markup_changed = _cue_text(block[timing_index + 1 :], source_format, allow_metadata_loss)
    if not text or any(not line.strip(" \t") or "-->" in line for line in text):
        raise build_conversion_validation_error(
            f"Subtitle cue {cue_number} contains invalid or empty text."
        )
    return _Cue(identifier, start_ms, end_ms, text, changed or markup_changed)


def _map_cue_text(line: str, transform: Callable[[str], str]) -> str:
    parts: list[str] = []
    cursor = 0
    for tag in re.finditer(_SHARED_TAG, line):
        parts.extend((transform(line[cursor : tag.start()]), tag.group()))
        cursor = tag.end()
    parts.append(transform(line[cursor:]))
    return "".join(parts)


def _decode_vtt_text(text: str) -> str:
    try:
        decoded = unescape(text)
    except ValueError as exception:
        raise build_conversion_validation_error(
            "The WebVTT cue contains an invalid character reference."
        ) from exception
    if "\r" in decoded or "\n" in decoded or re.search(_CUE_MARKUP, decoded):
        raise build_conversion_validation_error(
            "SRT cannot preserve WebVTT character references that resemble line breaks or tags."
        )
    return decoded


def _convert(
    path: str,
    output: ConversionStageWriter | None,
    _output_path: str,
    checkpoint: Callable[[], None],
    *,
    source_format: SubtitleFormat,
    target_format: SubtitleFormat,
    limits: SubtitleConversionLimits,
    allow_metadata_loss: bool,
) -> bool:
    with open_binary(path) as source:
        raw = source.read(limits.input_bytes + 1)
    if len(raw) > limits.input_bytes:
        raise PayloadTooLargeError("The subtitle exceeds its input byte limit.")
    try:
        content = raw.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
    except UnicodeDecodeError as error:
        raise build_conversion_validation_error("The subtitle must contain valid UTF-8.") from error
    if "\0" in content:
        raise build_conversion_validation_error("The subtitle contains a NUL character.")
    blocks = _subtitle_blocks(iter(content.split("\n")))
    changed = False
    if source_format == "vtt":
        header = next(blocks, ())
        if not header or not re.fullmatch(r"WEBVTT(?:[ \t].*)?", header[0]) or "-->" in header[0]:
            raise build_conversion_validation_error("The WebVTT signature is missing or invalid.")
        changed = header != ("WEBVTT",)
        if changed and not allow_metadata_loss:
            raise build_conversion_consent_error("SRT cannot preserve WebVTT header metadata.")
    elif output is not None:
        output.write_from_worker(b"WEBVTT\n\n")
    cue_count = 0
    previous_start_ms = 0
    transform = partial(escape, quote=False) if target_format == "vtt" else _decode_vtt_text
    for block in blocks:
        checkpoint()
        if source_format == "vtt" and (
            block[0] in {"STYLE", "REGION"} or re.fullmatch(r"NOTE(?:[ \t].*)?", block[0])
        ):
            if not allow_metadata_loss:
                raise build_conversion_consent_error(
                    "SRT cannot preserve WebVTT styles, regions or notes."
                )
            changed = True
            continue
        cue_count += 1
        if cue_count > limits.cues:
            raise PayloadTooLargeError("The subtitle exceeds its cue count limit.")
        cue = _parse_cue(block, cue_count, source_format, allow_metadata_loss)
        if cue.start_ms < previous_start_ms:
            raise build_conversion_validation_error(
                "Subtitle cue start times must be in chronological order."
            )
        previous_start_ms = cue.start_ms
        if output is not None:
            times = f"{_write_timestamp(cue.start_ms, target_format)} --> {_write_timestamp(cue.end_ms, target_format)}"
            lines = tuple(_map_cue_text(line, transform) for line in cue.text)
            if any(not line.strip(" \t") or "-->" in line for line in lines):
                raise build_conversion_validation_error(
                    f"Subtitle cue {cue_count} cannot preserve its text in the target format."
                )
            rendered = "\n".join((cue.identifier, times, *lines))
            output.write_from_worker(f"{rendered}\n\n".encode())
        changed |= cue.changed
    if not cue_count:
        raise build_conversion_validation_error("The subtitle contains no convertible cues.")
    checkpoint()
    return changed


def subtitle_content_type(target_format: SubtitleFormat) -> str:
    return "text/vtt" if target_format == "vtt" else "application/x-subrip"


def validate_encoded_subtitles(
    path: str,
    subtitle_format: SubtitleFormat,
    limits: SubtitleConversionLimits,
    checkpoint: Callable[[], None],
) -> None:
    _convert(
        path,
        None,
        path,
        checkpoint,
        source_format=subtitle_format,
        target_format=subtitle_format,
        limits=limits,
        allow_metadata_loss=True,
    )


def convert_subtitles(
    source_descriptor: int,
    *,
    source_format: SubtitleFormat,
    target_format: SubtitleFormat,
    limits: SubtitleConversionLimits,
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
    resources: ConversionResources,
    allow_metadata_loss: bool = False,
) -> AbstractAsyncContextManager[ConvertedFile]:
    descriptor = require_non_negative_int_strict(
        source_descriptor, error_message="Subtitle conversion requires a readable descriptor."
    )
    if (source_format, target_format) not in {("srt", "vtt"), ("vtt", "srt")}:
        raise build_conversion_validation_error(
            "The requested subtitle format pair is unsupported."
        )
    media_type = subtitle_content_type(target_format)
    return convert_staged_descriptor(
        descriptor,
        (f".{target_format}", media_type),
        _OPERATION,
        partial(
            _convert,
            source_format=source_format,
            target_format=target_format,
            limits=limits,
            allow_metadata_loss=allow_metadata_loss,
        ),
        limits=limits,
        resources=resources,
        deadline=deadline,
        cancellation=cancellation,
    )
