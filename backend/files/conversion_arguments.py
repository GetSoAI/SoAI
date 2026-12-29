"""SoAI - Validate local file conversion arguments [backend/files/conversion_arguments.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal, TypeGuard

from core.errors.exceptions import ValidationError
from core.files.path_policy import is_path_inside_directory
from core.files.upload_relative_paths import normalize_batch_upload_relative_path
from core.media.conversion_geometry import ConversionGeometry
from core.studio.artifact_refresh import StudioArtifactSnapshot
from core.types.json import is_json_dict
from core.validation.object_fields import require_exact_json_fields
from core.validation.strict_numbers import require_int_in_range_strict, require_positive_int_strict
from files.conversion_formats import (
    ConversionPair,
    normalize_conversion_target,
    resolve_conversion_destination,
    resolve_conversion_pair,
)
from files.conversion_options import ConversionOptions, validate_conversion_options

if TYPE_CHECKING:
    from core.types.json import JSONDict, JSONValue

    type ConversionAction = Literal["inspect", "plan", "convert", "register"]

__all__ = ("ConversionArguments", "parse_conversion_arguments")

_FIELDS = frozenset({"action", "file_path", "file_id", "target_format", "output_path", "options"})
_OPTIONS = frozenset(
    {
        "allow_metadata_loss",
        "sample_rate_hz",
        "channels",
        "bitrate_kbps",
        "video_codec",
        "width",
        "height",
        "image_quality",
        "pdf_page",
        "pdf_dpi",
        "worksheet",
        "subtitle_track",
    }
)


@dataclass(frozen=True, slots=True)
class ConversionArguments:
    action: ConversionAction
    file_path: str | None
    file_id: str | None
    target_format: str | None
    output_path: str | None
    options: ConversionOptions
    studio_artifact: StudioArtifactSnapshot | None = None

    def resolve_output(
        self, name: str, source_format: str, relative_path: str
    ) -> tuple[ConversionPair, str]:
        if self.target_format is None:
            raise ValidationError("Specify a target format.")
        try:
            pair = resolve_conversion_pair(name, self.target_format, source_format=source_format)
            validate_conversion_options(pair, self.options, planning=self.action == "plan")
            return pair, resolve_conversion_destination(relative_path, self.output_path, pair)
        except ValidationError as exception:
            if exception.public_message is None:
                exception.public_message = exception.message
            raise


def _text(payload: JSONDict, name: str) -> str | None:
    if name not in payload:
        return None
    value = payload[name]
    if not isinstance(value, str) or not value.strip() or len(value) > 4096:
        raise ValidationError(f"{name} must be a nonempty string.")
    return value


def _workspace_path(payload: JSONDict, name: str, workspace: str) -> str | None:
    value = _text(payload, name)
    if value is None:
        return None
    if os.path.isabs(value) and is_path_inside_directory(workspace, value):
        value = os.path.relpath(value, workspace)
    return normalize_batch_upload_relative_path(value.removeprefix("/"))


def _integer(payload: JSONDict, name: str) -> int | None:
    if name not in payload:
        return None
    return require_positive_int_strict(
        payload[name], error_message=f"{name} must be a positive integer."
    )


def _bounded_integer(payload: JSONDict, name: str, minimum: int, maximum: int) -> int | None:
    if name not in payload:
        return None
    return require_int_in_range_strict(
        payload[name],
        minimum=minimum,
        maximum=maximum,
        error_message=f"{name} must be an integer from {minimum} to {maximum}.",
    )


def _options(value: JSONValue) -> ConversionOptions:
    if not is_json_dict(value):
        raise ValidationError("Conversion options must be an object.")
    require_exact_json_fields(value, allowed_fields=_OPTIONS, label="Conversion options")
    allow_loss = value.get("allow_metadata_loss", False)
    if not isinstance(allow_loss, bool):
        raise ValidationError("allow_metadata_loss must be a boolean.")
    width, height = _integer(value, "width"), _integer(value, "height")
    return ConversionOptions(
        allow_metadata_loss=allow_loss,
        sample_rate_hz=_integer(value, "sample_rate_hz"),
        channels=_integer(value, "channels"),
        bitrate_kbps=_integer(value, "bitrate_kbps"),
        video_codec=_video_codec(value),
        geometry=(
            ConversionGeometry(width, height) if width is not None or height is not None else None
        ),
        image_quality=_bounded_integer(value, "image_quality", 1, 10),
        pdf_page=_integer(value, "pdf_page"),
        pdf_dpi=_bounded_integer(value, "pdf_dpi", 36, 300),
        worksheet=_text(value, "worksheet"),
        subtitle_track=_integer(value, "subtitle_track"),
    )


def _video_codec(payload: JSONDict) -> Literal["h264", "hevc", "vp9"] | None:
    value = _text(payload, "video_codec")
    match value:
        case "h264" | "hevc" | "vp9" | None:
            return value
        case _:
            raise ValidationError("video_codec must be h264, hevc, or vp9.")


def _is_action(value: JSONValue) -> TypeGuard[ConversionAction]:
    return isinstance(value, str) and value in ("inspect", "plan", "convert", "register")


def parse_conversion_arguments(
    payload: JSONDict | StudioArtifactSnapshot, *, workspace: str
) -> ConversionArguments:
    if isinstance(payload, StudioArtifactSnapshot):
        return ConversionArguments("register", None, None, None, None, ConversionOptions(), payload)
    require_exact_json_fields(payload, allowed_fields=_FIELDS, label="File conversion")
    action = payload.get("action", "convert")
    if not _is_action(action):
        raise ValidationError("Conversion action must be inspect, plan, convert, or register.")
    file_path = _workspace_path(payload, "file_path", workspace)
    file_id = _text(payload, "file_id")
    target = _text(payload, "target_format")
    output = _workspace_path(payload, "output_path", workspace)
    if file_id is not None and file_path is not None:
        raise ValidationError("Specify one file_path or file_id.")
    if action == "register" and set(payload) != {"action", "file_path"}:
        raise ValidationError("Register requires only a workspace file_path.")
    if action in ("plan", "convert") and (
        target is None or (file_path is None and file_id is None)
    ):
        raise ValidationError(
            "Conversion requires target_format and a source in file_path or file_id."
        )
    if action == "inspect" and payload.keys() - {"action", "file_path", "file_id"}:
        raise ValidationError("Inspect accepts only a source file.")
    return ConversionArguments(
        action,
        file_path,
        file_id,
        normalize_conversion_target(target) if target is not None else None,
        output,
        _options(payload["options"]) if "options" in payload else ConversionOptions(),
    )
