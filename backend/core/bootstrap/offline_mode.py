"""SoAI - Offline mode config parsing helpers (stdlib-only) [backend/core/bootstrap/offline_mode.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
import re
import stat

__all__ = (
    "parse_bool_literal",
    "read_yaml_boolean_key",
    "read_yaml_integer_key",
)

_OFFLINE_TRUE_LITERALS = frozenset(("1", "true", "yes", "on", "y", "t"))
_OFFLINE_FALSE_LITERALS = frozenset(("0", "false", "no", "off", "n", "f"))
_YAML_VERSION_DIRECTIVE = r"%YAML[ \t]+0*1\.0*[12](?:[ \t]+(?:#.*)?)?"


def parse_bool_literal(value: str) -> bool | None:
    cleaned = value.strip()
    if not cleaned:
        return None
    if cleaned.startswith("!!bool") or cleaned.startswith("!bool"):
        parts = cleaned.split(None, 1)
        if len(parts) == 1:
            return None
        cleaned = parts[1].strip()
    if len(cleaned) >= 2 and cleaned[0] == cleaned[-1] and cleaned[0] in {"'", '"'}:
        cleaned = cleaned[1:-1].strip()
    normalized = cleaned.lower()
    if normalized in _OFFLINE_TRUE_LITERALS:
        return True
    if normalized in _OFFLINE_FALSE_LITERALS:
        return False
    return None


def read_yaml_boolean_key(config_path: str, *, key: str, require_file: bool = False) -> bool | None:
    result: bool | None = None
    for literal in _read_yaml_key_literals(config_path, key=key, require_file=require_file):
        if not literal:
            raise ValueError(f"{key} must be set to a boolean value in config.yaml.")
        parsed = parse_bool_literal(literal)
        if parsed is None:
            raise ValueError(f"{key} must be a boolean value.")
        if result is not None and result != parsed:
            raise ValueError(f"{key} is defined multiple times with conflicting values.")
        result = parsed
    return result


def read_yaml_integer_key(config_path: str, *, key: str, require_file: bool = False) -> int | None:
    result: int | None = None
    for raw_literal in _read_yaml_key_literals(config_path, key=key, require_file=require_file):
        literal = raw_literal
        fields = literal.split(maxsplit=1)
        tagged = len(fields) == 2 and fields[0] == "!!int"
        if tagged:
            literal = fields[1].strip()
        quoted = len(literal) >= 2 and literal[0] == literal[-1] and literal[0] in {"'", '"'}
        if quoted:
            literal = literal[1:-1].strip()
        has_base_prefix = literal.lstrip("+-").startswith(("0b", "0o", "0x"))
        base = 0 if has_base_prefix and (tagged or not quoted) else 10
        try:
            parsed = int(literal, base)
        except ValueError as exception:
            raise ValueError(f"{key} must be a non-negative integer in config.yaml.") from exception
        if parsed < 0:
            raise ValueError(f"{key} must be a non-negative integer in config.yaml.")
        if result is not None and result != parsed:
            raise ValueError(f"{key} is defined multiple times with conflicting values.")
        result = parsed
    return result


def _read_yaml_key_literals(config_path: str, *, key: str, require_file: bool) -> list[str]:
    try:
        config_mode = os.stat(config_path).st_mode
    except FileNotFoundError:
        if require_file or os.path.islink(config_path):
            raise
        return []
    if not stat.S_ISREG(config_mode):
        raise ValueError("The configuration path must name a regular file.")
    parts = tuple(part for part in key.split(".") if part)
    if not parts:
        return []
    values: list[str] = []
    key_stack: list[tuple[int, str]] = []
    document_started = False
    document_closed = False
    awaiting_document_start = False
    with open(config_path, encoding="utf-8-sig", errors="strict") as config_file:
        for line in config_file:
            stripped = line.lstrip(" ")
            if not stripped.strip() or stripped.startswith("#"):
                continue
            indent_width = len(line) - len(stripped)
            if indent_width == 0:
                source = stripped.rstrip("\r\n")
                if (
                    not document_started
                    and not awaiting_document_start
                    and re.fullmatch(_YAML_VERSION_DIRECTIVE, source)
                ):
                    awaiting_document_start = True
                    continue
                marker, suffix = source[:3], source[3:]
                if marker in {"---", "..."} and (not suffix or suffix.startswith((" ", "\t"))):
                    suffix = suffix.strip(" \t")
                    if suffix and not suffix.startswith("#"):
                        raise ValueError(f"Use block mappings for {key} before bootstrapping SoAI.")
                    if marker == "---" and document_started:
                        raise ValueError(
                            f"Use a single document for {key} before bootstrapping SoAI."
                        )
                    if marker == "..." and not document_started:
                        raise ValueError(f"Use block mappings for {key} before bootstrapping SoAI.")
                    document_started = True
                    document_closed = marker == "..."
                    awaiting_document_start = False
                    continue
            if awaiting_document_start:
                raise ValueError(
                    f"Start the document with --- after the YAML directive in {key} configuration."
                )
            if document_closed:
                raise ValueError(f"Use a single document for {key} before bootstrapping SoAI.")
            while key_stack and key_stack[-1][0] >= indent_width:
                key_stack.pop()
            parent = tuple(part for _, part in key_stack)
            relevant = len(parent) < len(parts) and parent == parts[: len(parent)]
            document_started = True
            key_text, separator, raw_value = stripped.partition(":")
            segment = key_text.strip()
            escaped_key = segment.startswith('"') and "\\" in segment
            if relevant and (
                not separator
                or stripped.startswith(
                    ("{", "[", "?", ":", "- ", "\t", "%", "&", "*", "!", "\ufeff")
                )
                or segment == "<<"
                or escaped_key
            ):
                raise ValueError(f"Use block mappings for {key} before bootstrapping SoAI.")
            if not separator:
                continue
            if len(segment) >= 2 and segment[0] == segment[-1] and segment[0] in {"'", '"'}:
                segment = segment[1:-1]
            key_stack.append((indent_width, segment))
            current = (*parent, segment)
            if current != parts[: len(current)]:
                continue
            value_text = raw_value.split("#", 1)[0].strip()
            if current != parts:
                if value_text not in ("", "{}"):
                    raise ValueError(f"Use block mappings for {key} before bootstrapping SoAI.")
                continue
            values.append(value_text)
    if awaiting_document_start:
        raise ValueError(
            f"Start the document with --- after the YAML directive in {key} configuration."
        )
    return values
