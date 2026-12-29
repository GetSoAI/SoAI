"""SoAI - ARIA snapshot line parsing helpers [backend/mcp/tools/browser/aria_snapshot_lines.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import re
from collections.abc import Iterable

from core.serialization.json_parsing import parse_json_value_or_none
from core.types.json import JSONDict

__all__ = (
    "filter_snapshot_refs_by_roles",
    "filter_snapshot_text_by_roles",
    "parse_aria_snapshot_role_and_name",
)

QUOTED_KEY_PATTERN_TEXT = r"^(\s*[-*]?\s*)'((?:[^']|'')*)'"
ROLE_PATTERN_TEXT = r"^\s*[-*]?\s*([a-zA-Z][a-zA-Z0-9_-]*)(?=\s|:|$)"
QUOTED_NAME_SUFFIX_PATTERN_TEXT = r'\s*:?\s+("(?:[^"\\]|\\.)*")'


def _unquote_yaml_key(line: str) -> str:
    match = re.match(QUOTED_KEY_PATTERN_TEXT, line)
    if match is None:
        return line
    return match.group(1) + match.group(2).replace("''", "'")


def parse_aria_snapshot_role_and_name(line: str) -> tuple[str, str] | None:
    match = re.match(
        f"{ROLE_PATTERN_TEXT}{QUOTED_NAME_SUFFIX_PATTERN_TEXT}", _unquote_yaml_key(str(line or ""))
    )
    if match is None:
        return None
    name_value = parse_json_value_or_none(match.group(2), field="aria snapshot name")
    if not isinstance(name_value, str):
        return None
    role = match.group(1).strip()
    name = name_value.strip()
    if not role or not name:
        return None
    return (role, name)


def filter_snapshot_text_by_roles(snapshot_text: str, *, allowed_roles: set[str]) -> str:
    lines: list[str] = []
    for line in str(snapshot_text or "").splitlines():
        match = re.match(ROLE_PATTERN_TEXT, _unquote_yaml_key(line))
        if match is not None and match.group(1).lower() in allowed_roles:
            lines.append(line)
    return "\n".join(lines)


def filter_snapshot_refs_by_roles(
    refs: Iterable[JSONDict],
    *,
    allowed_roles: set[str],
) -> list[JSONDict]:
    filtered: list[JSONDict] = []
    for item in refs:
        role_raw = item.get("role")
        role = str(role_raw or "").strip().lower()
        if not role:
            continue
        if role in allowed_roles:
            filtered.append(item)
    return filtered
