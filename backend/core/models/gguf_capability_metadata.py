"""SoAI - Bounded GGUF capability metadata reader [backend/core/models/gguf_capability_metadata.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0


from __future__ import annotations

import hashlib
import os
from collections.abc import Callable
from dataclasses import dataclass, field
from io import BufferedReader
from typing import Literal

from core.errors.exceptions import ValidationError
from core.files.file_identity import FileIdentity
from core.filesystem.open_files import open_regular_binary_no_symlink

__all__ = ("GgufModelMetadata", "HASH_CHUNK_BYTES", "read_gguf_metadata")

HASH_CHUNK_BYTES = 1048576


@dataclass(frozen=True, slots=True)
class GgufModelMetadata:
    architecture: str
    vision: bool
    audio: bool
    pooling_type: int | None
    chat_template_sha256: str | None = None
    expert_count: int = 0
    general_type: str | None = None
    causal_attention: bool | None = None
    file_identity: FileIdentity = field(kw_only=True)
    general_name: str | None = None

    @property
    def auxiliary(self) -> bool:
        return self.general_type in {"adapter", "imatrix", "mmproj"} or self.architecture in {
            "clip",
            "controlvector",
        }

    def matches_current_file(self, path: str, *, storage_root: str) -> bool:
        with open_regular_binary_no_symlink(path, storage_root=storage_root) as stream:
            return self.file_identity.matches_descriptor_snapshot(
                FileIdentity.from_stat(os.fstat(stream.fileno()))
            )


def _read(stream: BufferedReader, size: int, limit: int) -> bytes:
    if size < 0 or stream.tell() + size > limit:
        raise ValidationError(
            "The GGUF metadata is truncated or too large. Download a valid model file."
        )
    value = stream.read(size)
    if len(value) != size:
        raise ValidationError("The GGUF metadata is truncated. Download a valid model file.")
    return value


def _integer(
    stream: BufferedReader, endian: Literal["little", "big"], limit: int, width: int
) -> int:
    return int.from_bytes(_read(stream, width, limit), endian)


def _string(stream: BufferedReader, endian: Literal["little", "big"], limit: int) -> str:
    size = _integer(stream, endian, limit, 8)
    if size > 1048576:
        raise ValidationError(
            "The GGUF metadata contains an oversized string. Select a valid model file."
        )
    try:
        return _read(stream, size, limit).decode("utf-8", errors="strict")
    except UnicodeDecodeError as exception:
        raise ValidationError(
            "The GGUF metadata contains invalid text. Select a valid model file."
        ) from exception


def _string_sha256(
    stream: BufferedReader,
    endian: Literal["little", "big"],
    limit: int,
    template_consumer: Callable[[str], None] | None,
) -> str:
    remaining = _integer(stream, endian, limit, 8)
    if stream.tell() + remaining > limit:
        raise ValidationError(
            "The GGUF metadata is truncated or too large. Download a valid model file."
        )
    if template_consumer is not None and remaining <= 1048576:
        content = _read(stream, remaining, limit)
        try:
            template = content.decode("utf-8")
        except UnicodeDecodeError:
            template = ""
        template_consumer(template)
        return hashlib.sha256(content).hexdigest()
    digest = hashlib.sha256()
    while remaining:
        chunk = _read(stream, min(remaining, HASH_CHUNK_BYTES), limit)
        digest.update(chunk)
        remaining -= len(chunk)
    return digest.hexdigest()


def _skip(
    stream: BufferedReader,
    value_type: int,
    endian: Literal["little", "big"],
    limit: int,
    depth: int = 0,
) -> None:
    widths = {0: 1, 1: 1, 2: 2, 3: 2, 4: 4, 5: 4, 6: 4, 7: 1, 10: 8, 11: 8, 12: 8}
    if value_type in widths:
        size = widths[value_type]
    elif value_type == 8:
        size = _integer(stream, endian, limit, 8)
    elif value_type == 9 and depth == 0:
        element_type = _integer(stream, endian, limit, 4)
        count = _integer(stream, endian, limit, 8)
        if count > 10000000:
            raise ValidationError(
                "The GGUF metadata array is too large. Select a valid model file."
            )
        if element_type == 8:
            position = stream.tell()
            for _index in range(count):
                if position + 8 > limit:
                    raise ValidationError("The GGUF metadata is truncated or too large.")
                encoded_size = stream.read(8)
                if len(encoded_size) != 8:
                    raise ValidationError("The GGUF metadata is truncated.")
                string_size = int.from_bytes(encoded_size, endian)
                position += 8 + string_size
                if position > limit:
                    raise ValidationError("The GGUF metadata is truncated or too large.")
                stream.seek(string_size, os.SEEK_CUR)
            return
        if element_type not in widths:
            for _index in range(count):
                _skip(stream, element_type, endian, limit, depth + 1)
            return
        size = count * widths[element_type]
    else:
        raise ValidationError(
            "The GGUF metadata uses an unsupported value type. Select a compatible model file."
        )
    if stream.tell() + size > limit:
        raise ValidationError(
            "The GGUF metadata is truncated or too large. Download a valid model file."
        )
    stream.seek(size, os.SEEK_CUR)


def _parse_gguf_metadata(
    stream: BufferedReader, identity: FileIdentity, template_consumer: Callable[[str], None] | None
) -> GgufModelMetadata:
    limit = min(identity.size, 268435456)
    magic = _read(stream, 4, limit)
    if magic not in (b"GGUF", b"FUGG"):
        raise ValidationError(
            "The selected file is not a valid GGUF model. Download a valid model file."
        )
    endian: Literal["little", "big"] = "little" if magic == b"GGUF" else "big"
    version = _integer(stream, endian, limit, 4)
    if version not in (2, 3):
        raise ValidationError("The GGUF version is unsupported. Select a GGUF V2 or V3 model.")
    _integer(stream, endian, limit, 8)
    count = _integer(stream, endian, limit, 8)
    if count > 1000000:
        raise ValidationError("The GGUF metadata has too many entries. Select a valid model file.")
    architecture = ""
    general_type: str | None = None
    general_name: str | None = None
    vision = False
    audio = False
    seen: set[str] = set()
    pooling_types: dict[str, int] = {}
    causal_attention: dict[str, bool] = {}
    expert_counts: dict[str, int] = {}
    chat_template_sha256: str | None = None
    for _index in range(count):
        key = _string(stream, endian, limit)
        value_type = _integer(stream, endian, limit, 4)
        if key in {
            "general.architecture",
            "general.type",
            "general.name",
            "clip.has_vision_encoder",
            "clip.has_audio_encoder",
        }:
            if key in seen:
                raise ValidationError(
                    "The GGUF contains conflicting modality metadata. Select a valid model file."
                )
            seen.add(key)
            if key in {"general.architecture", "general.type", "general.name"} and value_type == 8:
                value = _string(stream, endian, limit)
                if key == "general.architecture":
                    architecture = value
                elif key == "general.name":
                    general_name = value
                else:
                    general_type = value
            elif (
                key not in {"general.architecture", "general.type", "general.name"}
                and value_type == 7
            ):
                modality_value = _read(stream, 1, limit)
                if modality_value not in (b"\x00", b"\x01"):
                    raise ValidationError(
                        "The GGUF modality metadata is invalid. Select a valid model file."
                    )
                if key == "clip.has_vision_encoder":
                    vision = modality_value == b"\x01"
                else:
                    audio = modality_value == b"\x01"
            else:
                raise ValidationError(
                    "The GGUF modality metadata has an invalid type. Select a valid model file."
                )
        elif key == "tokenizer.chat_template" and value_type == 8:
            if chat_template_sha256 is not None:
                raise ValidationError("The GGUF contains duplicate chat templates.")
            chat_template_sha256 = _string_sha256(stream, endian, limit, template_consumer)
        elif key.endswith(".expert_count") and value_type == 4:
            if key in expert_counts:
                error = ValidationError(
                    "The GGUF expert metadata is ambiguous. Select a valid model file."
                )
                error.public_message = error.message
                raise error
            expert_counts[key] = _integer(stream, endian, limit, 4)
        elif key.endswith(".attention.causal"):
            if key in causal_attention or value_type != 7:
                raise ValidationError("The GGUF causal-attention metadata is invalid.")
            raw_value = _read(stream, 1, limit)
            if raw_value not in (b"\x00", b"\x01"):
                raise ValidationError("The GGUF causal-attention metadata is invalid.")
            causal_attention[key] = raw_value == b"\x01"
        elif key.endswith(".pooling_type"):
            if key in pooling_types or value_type not in (4, 5):
                raise ValidationError(
                    "The GGUF pooling metadata is invalid. Select a valid model file."
                )
            raw_value = _read(stream, 4, limit)
            pooling_types[key] = int.from_bytes(raw_value, endian, signed=value_type == 5)
        else:
            _skip(stream, value_type, endian, limit)
    return GgufModelMetadata(
        architecture,
        vision,
        audio,
        pooling_types.get(f"{architecture}.pooling_type"),
        chat_template_sha256,
        expert_counts.get(f"{architecture}.expert_count", 0),
        general_type,
        causal_attention.get(f"{architecture}.attention.causal"),
        general_name,
        file_identity=identity,
    )


def read_gguf_metadata(
    path: str,
    *,
    storage_root: str | None = None,
    template_consumer: Callable[[str], None] | None = None,
) -> GgufModelMetadata:
    root = storage_root or os.path.dirname(os.path.abspath(path))
    changed_message = "The model file changed during inspection. Retry with a stable model file."
    try:
        with open_regular_binary_no_symlink(path, storage_root=root) as stream:
            identity = FileIdentity.from_stat(os.fstat(stream.fileno()))
            try:
                return _parse_gguf_metadata(stream, identity, template_consumer)
            except ValidationError as error:
                error.details = {**(error.details or {}), "reason": "invalid_artifact"}
                raise
            finally:
                current_identity = FileIdentity.from_stat(os.fstat(stream.fileno()))
                with open_regular_binary_no_symlink(
                    path, storage_root=root, open_message=changed_message
                ) as current_path:
                    path_identity = FileIdentity.from_stat(os.fstat(current_path.fileno()))
                if not identity.matches_descriptor_snapshot(
                    current_identity
                ) or not identity.matches_descriptor_snapshot(path_identity):
                    raise ValidationError(changed_message)
    except ValidationError as error:
        error.public_message = error.message
        raise
