"""SoAI - Authored audio and video metadata from complete probes [backend/core/media/probe_metadata.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.files.content_errors import build_conversion_validation_error
from core.types.json import is_json_dict
from core.validation.numbers import coerce_int_from_json
from core.validation.strings import coerce_optional_trimmed_str

if TYPE_CHECKING:
    from core.types.json import JSONDict

__all__ = ("audio_display_tag_entries", "media_has_authored_metadata", "project_audio_tags")

_AUTOMATIC_TAGS = frozenset(
    {"duration", "major_brand", "minor_version", "compatible_brands", "handler_name", "vendor_id"}
)


_TRACK_TAG_ALIASES = ("track", "tracknumber", "wm/tracknumber", "trck")
_AUDIO_TAG_ALIASES = (
    ("title", ("title", "titl")),
    ("artist", ("artist", "artists", "author", "wm/artists")),
    ("album", ("album", "wm/albumtitle")),
    ("album_artist", ("album_artist", "albumartist", "wm/albumartist")),
    ("genre", ("genre", "wm/genre")),
    ("year", ("date", "year", "wm/year")),
    ("track", _TRACK_TAG_ALIASES),
    ("composer", ("composer", "imus", "wm/composer")),
)


def audio_display_tag_entries() -> str:
    fields = ",".join(alias for _, aliases in _AUDIO_TAG_ALIASES for alias in aliases)
    return f"format_tags={fields}:stream_tags={fields}"


def project_audio_tags(section: JSONDict) -> dict[str, str]:
    raw_tags = section.get("tags")
    if not isinstance(raw_tags, dict):
        return {}
    normalized: dict[str, str] = {}
    for raw_key, raw_value in raw_tags.items():
        key = raw_key.lower()
        value = coerce_optional_trimmed_str(raw_value)
        if value is None:
            continue
        if key in _TRACK_TAG_ALIASES:
            numerator = value.partition("/")[0].strip()
            track = coerce_int_from_json(numerator) if numerator.isdecimal() else None
            if track is None:
                continue
            value = str(track)
        if key == raw_key or key not in normalized:
            normalized[key] = value
    return {
        field: normalized[alias]
        for field, aliases in _AUDIO_TAG_ALIASES
        if (alias := next((candidate for candidate in aliases if candidate in normalized), None))
        is not None
    }


def _has_authored_tags(section: JSONDict) -> bool:
    tags = section.get("tags")
    if tags is None:
        return False
    if not is_json_dict(tags):
        raise build_conversion_validation_error("The source's media tags could not be inspected.")
    for key, value in tags.items():
        normalized = key.casefold()
        if not isinstance(value, str):
            raise build_conversion_validation_error(
                "The source's media tags could not be inspected."
            )
        if normalized in _AUTOMATIC_TAGS or not value.strip():
            continue
        if normalized == "encoder" and value.casefold().startswith(("lavf", "lavc")):
            continue
        if normalized != "language" or value != "und":
            return True
    return False


def media_has_authored_metadata(
    document: JSONDict, streams: list[JSONDict], container: JSONDict
) -> bool:
    chapters = document.get("chapters")
    if chapters is not None and not isinstance(chapters, list):
        raise build_conversion_validation_error(
            "The source's media chapters could not be inspected."
        )
    return (
        bool(chapters)
        or _has_authored_tags(container)
        or any(_has_authored_tags(stream) for stream in streams)
    )
