"""SoAI - Plugin-declared Windows guest provisioning plans [backend/plugins/manager/windows_guest_dependencies.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import base64
import binascii
import hashlib
import os
import re
from dataclasses import dataclass
from urllib.parse import urlsplit

from core.concurrency.joined_thread_call import run_joined_thread_call
from core.errors.exceptions import SecurityError
from core.files.file_identity import FileIdentity
from core.filesystem.open_files import open_binary
from core.hardware.protocols_storage import DiskSpaceReservationLeaseProtocol
from core.hardware.reservation_claims import claim_reserved_write
from core.network.urls import require_absolute_http_url
from core.plugins.backend_variant_ids import require_backend_variant_id
from core.serialization.json import serialize_json_compact_stable
from core.serialization.sha256_hexdigest import require_canonical_sha256_hexdigest
from core.types.json import JSONDict, JSONValue
from core.validation.strict_numbers import require_positive_int_strict
from plugins.manager.windows_guest_images import RegistryBlob

__all__ = (
    "artifact_path",
    "decode_guest_plan",
    "GuestDependency",
    "GuestPlan",
    "write_guest_content",
)

_MAX_ARTIFACTS = 4096
_MAX_CONTENT_BYTES = 16 * 1024 * 1024
_FILENAME = r"[a-zA-Z0-9_][a-zA-Z0-9._+-]{0,230}"


@dataclass(frozen=True, slots=True)
class GuestDependency:
    source: str | bytes | RegistryBlob
    digest: str
    filename: str


@dataclass(frozen=True, slots=True)
class GuestPlan:
    variant: str
    dependencies: tuple[GuestDependency, ...]
    required_bytes: int
    digest: str


def artifact_path(url: str) -> str:
    parsed = urlsplit(require_absolute_http_url(url))
    if parsed.scheme != "https" or parsed.username is not None or parsed.fragment or parsed.query:
        raise SecurityError("The Windows guest artifact requires a public HTTPS source.")
    return parsed.path


def _dependency(entry: JSONValue) -> GuestDependency:
    if not isinstance(entry, dict):
        raise SecurityError("Invalid guest artifact.")
    filename = entry.get("filename")
    digest = entry.get("sha256")
    sources = entry.keys() & {"url", "registry", "content"}
    if (
        not isinstance(filename, str)
        or not re.fullmatch(_FILENAME, filename)
        or not isinstance(digest, str)
        or len(sources) != 1
        or entry.keys() - {"filename", "sha256", *sources}
    ):
        raise SecurityError("Invalid guest artifact declaration.")
    digest = require_canonical_sha256_hexdigest(digest, label="Guest artifact")
    source: str | bytes | RegistryBlob
    match next(iter(sources)):
        case "url":
            url = entry["url"]
            if not isinstance(url, str):
                raise SecurityError("Invalid guest artifact source.")
            artifact_path(url)
            source = url
        case "registry":
            registry = entry["registry"]
            if not isinstance(registry, dict) or registry.keys() != {"repository", "size"}:
                raise SecurityError("Invalid guest registry artifact.")
            repository = registry["repository"]
            if not isinstance(repository, str):
                raise SecurityError("Invalid guest registry repository.")
            source = RegistryBlob(
                repository,
                digest,
                require_positive_int_strict(
                    registry["size"], error_message="Invalid guest registry artifact size."
                ),
            )
        case _:
            content = entry["content"]
            if not isinstance(content, str):
                raise SecurityError("Invalid guest artifact content.")
            try:
                source = base64.b64decode(content, validate=True)
            except binascii.Error as exception:
                raise SecurityError("Invalid guest artifact content.") from exception
            if hashlib.sha256(source).hexdigest() != digest:
                raise SecurityError("Guest artifact content does not match its digest.")
    return GuestDependency(source, digest, filename)


def decode_guest_plan(payload: JSONDict) -> GuestPlan:
    variant = payload.get("variant")
    artifacts = payload.get("artifacts")
    if (
        payload.keys() != {"variant", "artifacts", "required_bytes"}
        or not isinstance(variant, str)
        or not isinstance(artifacts, list)
        or not artifacts
        or len(artifacts) > _MAX_ARTIFACTS
    ):
        raise SecurityError("Invalid Windows guest provisioning plan.")
    dependencies = [_dependency(entry) for entry in artifacts]
    content_bytes = sum(len(item.source) for item in dependencies if isinstance(item.source, bytes))
    if (
        content_bytes > _MAX_CONTENT_BYTES
        or len({item.filename.casefold() for item in dependencies}) != len(dependencies)
        or len({item.digest for item in dependencies}) != len(dependencies)
    ):
        raise SecurityError("Duplicate or oversized Windows guest artifacts.")
    return GuestPlan(
        require_backend_variant_id(variant),
        tuple(dependencies),
        require_positive_int_strict(
            payload["required_bytes"], error_message="Invalid Windows guest storage requirement."
        ),
        hashlib.sha256(serialize_json_compact_stable(payload).encode("utf-8")).hexdigest(),
    )


async def write_guest_content(
    path: str,
    source: bytes | tuple[GuestDependency, ...],
    reservation: DiskSpaceReservationLeaseProtocol,
) -> FileIdentity:
    content = (
        source
        if isinstance(source, bytes)
        else serialize_json_compact_stable(
            {entry.filename: entry.digest for entry in source}
        ).encode("ascii")
    )

    def write() -> FileIdentity:
        with (
            claim_reserved_write(reservation, size_bytes=len(content)),
            open_binary(path, mode="xb") as target,
        ):
            target.write(content)
            target.flush()
            os.fsync(target.fileno())
            opened = FileIdentity.from_stat(os.fstat(target.fileno()))
        closed = FileIdentity.from_stat(os.lstat(path))
        if not closed.matches_file_object(opened) or closed.size != len(content):
            raise SecurityError("Guest content changed during staging.")
        return closed

    return await run_joined_thread_call(
        write, task_name="stage-guest-resource", retain_resources_until_complete=True
    )
