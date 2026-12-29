"""SoAI - Bounded XML members of spreadsheet packages [backend/core/files/spreadsheet_xml_package.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile, ZipFile, ZipInfo

from defusedxml.common import DefusedXmlException
from defusedxml.ElementTree import fromstring

from core.archives.resource_limits import ArchivePlanningBudget, default_archive_resource_limits
from core.archives.zip_bounded_read import iter_bounded_zip_member
from core.archives.zip_directory_budget import validate_zip_directory_budget
from core.archives.zip_plan import ZipPlanPolicy, build_validated_zip_plan
from core.config.byte_sizes import MIB_BYTES
from core.errors.exceptions import ValidationError
from core.filesystem.open_files import open_binary

if TYPE_CHECKING:
    from collections.abc import Callable, Generator
    from io import BufferedReader
    from xml.etree.ElementTree import Element

__all__ = ("MAX_SPREADSHEET_MEMBER_BYTES", "SpreadsheetXmlPackage", "open_spreadsheet_package")

MAX_SPREADSHEET_MEMBER_BYTES = 16 * MIB_BYTES


@dataclass(frozen=True, slots=True)
class SpreadsheetXmlPackage:
    handle: BufferedReader
    archive: ZipFile
    members: dict[str, ZipInfo]
    budget: ArchivePlanningBudget
    checkpoint: Callable[[], None]

    def read(self, name: str) -> bytes:
        member = self.members.get(name)
        if member is None:
            raise ValidationError("The spreadsheet package is missing a required member.")
        decompressed = iter_bounded_zip_member(
            self.handle,
            self.archive,
            member,
            metadata_budget=self.budget,
            maximum_bytes=MAX_SPREADSHEET_MEMBER_BYTES,
            maximum_decoder_memory_bytes=MAX_SPREADSHEET_MEMBER_BYTES,
        )
        chunks = bytearray()
        for chunk in decompressed:
            self.checkpoint()
            chunks.extend(chunk)
        return bytes(chunks)

    def xml(self, name: str) -> Element:
        self.checkpoint()
        try:
            return fromstring(self.read(name), forbid_dtd=True)
        except (ParseError, DefusedXmlException) as error:
            raise ValidationError("The spreadsheet contains invalid or unsupported XML.") from error


@contextmanager
def open_spreadsheet_package(
    path: str, checkpoint: Callable[[], None]
) -> Generator[SpreadsheetXmlPackage]:
    limits = replace(
        default_archive_resource_limits(),
        max_members=1024,
        max_materialized_entries=4096,
        max_expanded_bytes=64 * MIB_BYTES,
        max_aggregate_metadata_bytes=2 * MIB_BYTES,
    )
    try:
        with open_binary(path) as handle:
            validate_zip_directory_budget(handle, limits)
            with ZipFile(handle) as archive:
                plan = build_validated_zip_plan(
                    archive, policy=ZipPlanPolicy.strict_portable_paths(resource_limits=limits)
                )
                yield SpreadsheetXmlPackage(
                    handle,
                    archive,
                    {
                        member.archive_path: member.zip_info
                        for member in plan.members
                        if not member.is_directory
                    },
                    ArchivePlanningBudget(limits),
                    checkpoint,
                )
    except BadZipFile as error:
        raise ValidationError("The spreadsheet package is not a valid ZIP file.") from error
