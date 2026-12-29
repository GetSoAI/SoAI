"""SoAI - Internal HTML-to-Markdown renderer [backend/core/web/html_markdown.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import re
from collections.abc import Callable

from bs4 import BeautifulSoup, Tag

from core.errors.exceptions import PayloadTooLargeError, ValidationError
from core.text.utf8_budget import Utf8OutputBudget
from core.web.markdown_inline import (
    IGNORED_HTML_TAGS,
    code_fence,
    escape_table_cell,
    indent_block,
    normalize_inline_whitespace,
    render_inline_children,
    render_inline_fragment,
)

__all__ = ("convert_html_to_markdown", "detect_code_language")

_CONTAINER_TAGS: frozenset[str] = frozenset(
    {"html", "body", "main", "article", "section", "div", "header", "footer", "aside"},
)
_BLOCK_TAGS: frozenset[str] = frozenset(
    {
        "html",
        "body",
        "main",
        "article",
        "section",
        "div",
        "header",
        "footer",
        "aside",
        "p",
        "pre",
        "blockquote",
        "ul",
        "ol",
        "table",
        "hr",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
    },
)


_LANGUAGE_CLASS_PATTERN_SOURCE: str = r"(?:language|lang|highlight|brush|code)-(\w[\w+#.-]*)"
_LANGUAGE_CLASS_PATTERN_FLAGS: int = re.IGNORECASE


def _extract_language_from_classes(node: Tag) -> str:
    raw_class = node.get("class")
    if not raw_class:
        return ""
    class_list: list[str] = raw_class if isinstance(raw_class, list) else [raw_class]
    for class_name in class_list:
        match = re.search(
            _LANGUAGE_CLASS_PATTERN_SOURCE, str(class_name), _LANGUAGE_CLASS_PATTERN_FLAGS
        )
        if match:
            return match.group(1).lower()
    return ""


def detect_code_language(element: Tag) -> str:
    for node in (element, element.parent):
        if not isinstance(node, Tag):
            continue
        result = _extract_language_from_classes(node)
        if result:
            return result
    for child in element.find_all("code", recursive=False):
        if isinstance(child, Tag):
            result = _extract_language_from_classes(child)
            if result:
                return result
    return ""


def _render_heading(node: Tag) -> str:
    tag_name = str(node.name or "").lower()
    level = int(tag_name[1]) if len(tag_name) == 2 and tag_name[1].isdigit() else 1
    text = render_inline_children(node)
    if not text:
        return ""
    return f"{'#' * level} {text}"


def _render_preformatted(node: Tag) -> str:
    code_node = node.find("code")
    source_node = code_node if isinstance(code_node, Tag) else node
    code_text = source_node.get_text()
    if not code_text.strip():
        return ""
    language = detect_code_language(source_node)
    fence = code_fence(code_text)
    opening = fence + language if language else fence
    closing_separator = "" if code_text.endswith("\n") else "\n"
    return f"{opening}\n{code_text}{closing_separator}{fence}"


def _render_table(
    node: Tag, maximum_bytes: int | None, check_stopped: Callable[[], None] | None
) -> str:
    rows: list[list[str]] = []
    column_count = 0
    table_budget = Utf8OutputBudget(
        maximum_bytes, "The Markdown table exceeds the conversion output limit."
    )
    for row in node.descendants:
        if check_stopped is not None:
            check_stopped()
        if not isinstance(row, Tag) or row.name != "tr":
            continue
        cells = row.find_all(("th", "td"), recursive=False)
        if not cells:
            continue
        column_count = max(column_count, len(cells))
        row_overhead = 3 * column_count + 1
        row_count = len(rows) + 1
        overhead = (row_count + 1) * row_overhead + 3 * column_count + row_count
        if maximum_bytes is not None:
            table_budget.maximum_bytes = maximum_bytes - overhead
            if table_budget.used_bytes > table_budget.maximum_bytes:
                raise PayloadTooLargeError(table_budget.limit_message)
        rendered_row: list[str] = []
        for cell in cells:
            rendered_cell = escape_table_cell(render_inline_children(cell))
            table_budget.add(rendered_cell)
            rendered_row.append(rendered_cell)
        rows.append(rendered_row)
    if not rows:
        return ""
    padded_rows = [row + [""] * (column_count - len(row)) for row in rows]
    header = padded_rows[0]
    body = padded_rows[1:]
    separator = ["---"] * column_count
    lines = [
        f"| {' | '.join(header)} |",
        f"| {' | '.join(separator)} |",
    ]
    for rendered_row in body:
        lines.append(f"| {' | '.join(rendered_row)} |")
    return "\n".join(lines)


def _render_list_item(
    node: Tag,
    marker: str,
    maximum_bytes: int | None,
    check_stopped: Callable[[], None] | None,
) -> str:
    blocks = _render_block_children(node, maximum_bytes, check_stopped)
    if not blocks:
        return marker.rstrip()
    first_block_lines = blocks[0].splitlines()
    lines: list[str]
    if _starts_with_nested_list(node):
        lines = [marker.rstrip()]
        for line in first_block_lines:
            lines.append((f"  {line}") if line else "")
    else:
        lines = [marker + first_block_lines[0]]
        for line in first_block_lines[1:]:
            lines.append((f"  {line}") if line else "")
    for block in blocks[1:]:
        indented = indent_block(block)
        if indented:
            lines.append(indented)
    return "\n".join(lines)


def _render_list(
    node: Tag, maximum_bytes: int | None, check_stopped: Callable[[], None] | None
) -> str:
    rendered_items: list[str] = []
    budget = Utf8OutputBudget(maximum_bytes, "Markdown list exceeds the conversion output limit.")
    is_ordered = str(node.name or "").lower() == "ol"
    item_index = _resolve_list_start(node) if is_ordered else 1
    for child in node.children:
        if not isinstance(child, Tag) or str(child.name or "").lower() != "li":
            continue
        marker = f"{item_index}. " if is_ordered else "- "
        remaining = (
            None
            if maximum_bytes is None
            else maximum_bytes - budget.used_bytes - int(bool(rendered_items))
        )
        if check_stopped is not None:
            check_stopped()
        item = _render_list_item(child, marker, remaining, check_stopped)
        if item:
            budget.append(rendered_items, item, separator="\n")
        if is_ordered:
            item_index += 1
    return "\n".join(rendered_items)


def _render_blockquote(
    node: Tag, maximum_bytes: int | None, check_stopped: Callable[[], None] | None
) -> str:
    rendered = "\n\n".join(_render_block_children(node, maximum_bytes, check_stopped))
    if not rendered:
        return ""
    return "\n".join((f"> {line}") if line else ">" for line in rendered.splitlines())


def _resolve_list_start(node: Tag) -> int:
    start_value = node.get("start")
    if isinstance(start_value, bool) or start_value is None:
        return 1
    if not isinstance(start_value, str):
        return 1
    try:
        parsed = int(start_value)
    except (TypeError, ValueError):
        return 1
    return max(parsed, 1)


def _starts_with_nested_list(
    node: Tag,
) -> bool:
    for child in node.children:
        if not isinstance(child, Tag):
            if render_inline_fragment(
                child,
            ).strip():
                return False
            continue
        tag_name = str(child.name or "").lower()
        if tag_name in IGNORED_HTML_TAGS:
            continue
        return tag_name in {"ul", "ol"}
    return False


def _render_block_children(
    node: Tag | BeautifulSoup,
    maximum_bytes: int | None,
    check_stopped: Callable[[], None] | None,
) -> list[str]:
    blocks: list[str] = []
    inline_fragments: list[str] = []
    budget = Utf8OutputBudget(maximum_bytes, "Markdown exceeds the conversion output limit.")

    def append_block(block: str) -> None:
        budget.append(blocks, block, separator="\n\n")

    for child in node.children:
        if check_stopped is not None:
            check_stopped()
        if not isinstance(child, Tag):
            inline_fragments.append(
                render_inline_fragment(
                    child,
                ),
            )
            continue
        tag_name = str(child.name or "").lower()
        if tag_name in IGNORED_HTML_TAGS:
            continue
        if tag_name in _BLOCK_TAGS:
            inline_block = normalize_inline_whitespace("".join(inline_fragments))
            if inline_block:
                append_block(inline_block)
            inline_fragments = []
            remaining = (
                None
                if maximum_bytes is None
                else maximum_bytes - budget.used_bytes - (2 if blocks else 0)
            )
            rendered = _render_block_node(child, remaining, check_stopped)
            if rendered:
                append_block(rendered)
            continue
        inline_fragments.append(
            render_inline_fragment(
                child,
            ),
        )
    inline_block = normalize_inline_whitespace("".join(inline_fragments))
    if inline_block:
        append_block(inline_block)
    return blocks


def _render_block_node(
    node: Tag, maximum_bytes: int | None, check_stopped: Callable[[], None] | None
) -> str:
    tag_name = str(node.name or "").lower()
    if tag_name in _CONTAINER_TAGS:
        return "\n\n".join(_render_block_children(node, maximum_bytes, check_stopped))
    if tag_name == "p":
        return render_inline_children(node)
    if tag_name in {"h1", "h2", "h3", "h4", "h5", "h6"}:
        return _render_heading(node)
    if tag_name == "pre":
        return _render_preformatted(node)
    if tag_name in {"ul", "ol"}:
        return _render_list(node, maximum_bytes, check_stopped)
    if tag_name == "blockquote":
        return _render_blockquote(node, maximum_bytes, check_stopped)
    if tag_name == "table":
        return _render_table(node, maximum_bytes, check_stopped)
    if tag_name == "hr":
        return "---"
    return render_inline_children(node)


def convert_html_to_markdown(
    html_str: str,
    *,
    require_markup: bool = False,
    maximum_bytes: int | None = None,
    check_stopped: Callable[[], None] | None = None,
) -> str:
    if check_stopped is not None:
        check_stopped()
    soup = BeautifulSoup(html_str, "html.parser")
    if require_markup and soup.find(True) is None:
        raise ValidationError("The source does not contain HTML markup.")
    try:
        block_limit = None if maximum_bytes is None else maximum_bytes - 1
        rendered = "\n\n".join(_render_block_children(soup, block_limit, check_stopped))
    except RecursionError as exception:
        raise ValidationError("HTML markup is nested too deeply to render.") from exception
    return f"{rendered}\n" if rendered else ""
