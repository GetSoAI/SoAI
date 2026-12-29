"""SoAI - Managed Java runtime binary lookup [backend/core/bootstrap/java_runtime_archive.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os

from core.errors.exceptions import StateError, ValidationError
from core.filesystem.open_files import open_regular_binary_no_symlink

__all__ = ("find_java_binary", "require_java_runtime_layout")


def find_java_binary(extracted_root: str) -> str:
    candidates: list[str] = []
    for dirpath, _, filenames in os.walk(extracted_root):
        base = os.path.basename(dirpath).lower()
        if base != "bin":
            continue
        for filename in filenames:
            lowered = filename.lower()
            if lowered in ("java", "java.exe"):
                candidates.append(os.path.join(dirpath, filename))
    if not candidates:
        raise StateError("Managed Java runtime install is missing a java binary.")
    candidates_sorted = sorted(
        candidates,
        key=lambda path: len(os.path.normpath(path).split(os.sep)),
    )
    java_bin = os.path.abspath(candidates_sorted[0])
    if not os.path.isfile(java_bin):
        raise StateError("Managed Java runtime java binary path is invalid.")
    return java_bin


def require_java_runtime_layout(java_home: str, *, platform_id: str, release: str) -> str:
    windows = platform_id.startswith("windows-")
    java_binary = os.path.join(java_home, "bin", "java.exe" if windows else "java")
    library_components = (
        ("bin", "server", "jvm.dll")
        if windows
        else ("lib", "server", "libjvm.dylib" if platform_id.startswith("darwin-") else "libjvm.so")
    )
    try:
        for path in (java_binary, os.path.join(java_home, *library_components)):
            with open_regular_binary_no_symlink(path, storage_root=java_home) as handle:
                if os.fstat(handle.fileno()).st_size <= 0:
                    raise StateError("Managed Java runtime contains an empty native file.")
        with open_regular_binary_no_symlink(
            os.path.join(java_home, "release"), storage_root=java_home
        ) as handle:
            contents = handle.read(65537)
        if len(contents) > 65536:
            raise StateError("Managed Java release metadata is too large.")
        metadata: dict[str, str] = {}
        for line in contents.decode("utf-8", errors="strict").splitlines():
            if "=" in line:
                field_name, value = line.split("=", 1)
                metadata[field_name] = value
        if (
            metadata.get("JAVA_VERSION") != f'"{release.split("+", 1)[0]}"'
            or metadata.get("JAVA_RUNTIME_VERSION") != f'"{release}-LTS"'
        ):
            raise StateError(
                "Managed Java runtime release metadata does not match its selected pin."
            )
    except (OSError, UnicodeError, ValidationError) as exception:
        raise StateError("Managed Java runtime layout is missing or unsafe.") from exception
    return java_binary
