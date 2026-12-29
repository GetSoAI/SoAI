"""SoAI - Shared file extension catalog [backend/core/files/extensions/catalog.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from functools import cache

from core.files.extensions.archives import (
    COMPRESSED_EXTENSIONS,
    ISO_EXTENSIONS,
    TAR_EXTENSIONS,
    ZIP_EXTENSIONS,
)
from core.files.extensions.binaries_extensions_archives_and_disk_images import (
    BINARY_EXTENSIONS_ARCHIVES_AND_DISK_IMAGES,
)
from core.files.extensions.binaries_extensions_design_and_fonts import (
    BINARY_EXTENSIONS_DESIGN_AND_FONTS,
)
from core.files.extensions.binaries_extensions_diagnostics_and_profiling import (
    BINARY_EXTENSIONS_DIAGNOSTICS_AND_PROFILING,
)
from core.files.extensions.binaries_extensions_executables import (
    BINARY_EXTENSIONS_EXECUTABLES,
)
from core.files.extensions.binaries_extensions_firmware_and_filesystems import (
    BINARY_EXTENSIONS_FIRMWARE_AND_FILESYSTEMS,
)
from core.files.extensions.binaries_extensions_games_and_roms import (
    BINARY_EXTENSIONS_GAMES_AND_ROMS,
)
from core.files.extensions.binaries_extensions_media_misc import (
    BINARY_EXTENSIONS_MEDIA_MISC,
)
from core.files.extensions.binaries_extensions_packages_and_bundles import (
    BINARY_EXTENSIONS_PACKAGES_AND_BUNDLES,
)
from core.files.extensions.binaries_extensions_storage_and_data import (
    BINARY_EXTENSIONS_STORAGE_AND_DATA,
)
from core.files.extensions.documents import (
    DOCX_EXTENSIONS,
    HTML_EXTENSIONS,
    MOBI_EXTENSIONS,
    ODF_GENERIC_EXTENSIONS,
    ODP_EXTENSIONS,
    ODS_EXTENSIONS,
    ODT_EXTENSIONS,
    PPTX_EXTENSIONS,
    XLSX_EXTENSIONS,
)
from core.files.extensions.media import (
    AUDIO_EXTENSIONS,
    IMAGE_EXTENSIONS,
    VIDEO_EXTENSIONS,
)
from core.files.extensions.messaging import MESSAGING_EXTENSIONS
from core.files.text_extensions import TEXT_EXTENSIONS

__all__ = (
    "IPYNB_EXTENSION",
    "RAR_EXTENSION",
    "binary_file_extensions",
    "known_file_extensions",
    "tika_extension_groups",
)

IPYNB_EXTENSION = "ipynb"
RAR_EXTENSION = "rar"

_TIKA_EXTENSIONS = frozenset(
    (
        "pdf",
        "doc",
        "docx",
        "docm",
        "dotx",
        "dotm",
        "xls",
        "xlsx",
        "xlsm",
        "xltx",
        "xltm",
        "ppt",
        "pptx",
        "pptm",
        "potx",
        "potm",
        "ppsx",
        "ppsm",
        "rtf",
        "odt",
        "ods",
        "odp",
        "odg",
        "odb",
        "odf",
        "odc",
        "odi",
        "odm",
        "epub",
        "mobi",
        "azw",
        "azw3",
        "fb2",
        "eml",
        "msg",
        "mbox",
        "html",
        "htm",
        "xhtml",
        "csv",
        "tsv",
        "xml",
        "json",
        "7z",
        "tar",
        "gz",
        "gzip",
        "bz2",
        "xz",
        "lzma",
        "zst",
        "zstd",
        "iso",
        "udf",
        *ZIP_EXTENSIONS,
    ),
)


@cache
def tika_extension_groups() -> tuple[frozenset[str], ...]:
    return (
        _TIKA_EXTENSIONS,
        ODT_EXTENSIONS | ODS_EXTENSIONS | ODP_EXTENSIONS | ODF_GENERIC_EXTENSIONS,
        DOCX_EXTENSIONS | XLSX_EXTENSIONS | PPTX_EXTENSIONS,
        HTML_EXTENSIONS | MOBI_EXTENSIONS | TAR_EXTENSIONS | ISO_EXTENSIONS,
        COMPRESSED_EXTENSIONS,
    )


@cache
def binary_file_extensions() -> frozenset[str]:
    return (
        BINARY_EXTENSIONS_ARCHIVES_AND_DISK_IMAGES
        | BINARY_EXTENSIONS_DESIGN_AND_FONTS
        | BINARY_EXTENSIONS_DIAGNOSTICS_AND_PROFILING
        | BINARY_EXTENSIONS_EXECUTABLES
        | BINARY_EXTENSIONS_FIRMWARE_AND_FILESYSTEMS
        | BINARY_EXTENSIONS_GAMES_AND_ROMS
        | BINARY_EXTENSIONS_PACKAGES_AND_BUNDLES
        | BINARY_EXTENSIONS_MEDIA_MISC
        | BINARY_EXTENSIONS_STORAGE_AND_DATA
    )


@cache
def known_file_extensions() -> frozenset[str]:
    return frozenset((IPYNB_EXTENSION, RAR_EXTENSION)).union(
        *tika_extension_groups(),
        TEXT_EXTENSIONS,
        binary_file_extensions(),
        IMAGE_EXTENSIONS,
        AUDIO_EXTENSIONS,
        VIDEO_EXTENSIONS,
        MESSAGING_EXTENSIONS,
    )
