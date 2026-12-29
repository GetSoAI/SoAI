"""SoAI - Request-scoped tool schema relevance [backend/core/mcp/tool_schema_search.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter
from typing import TYPE_CHECKING

from core.mcp.browser_tool_names import BROWSER_RESEARCH_TOOLS
from core.mcp.tool_request_signals import TECHNICAL_TOOL_KEYWORDS, extract_request_tool_signals
from core.types.json_value import coerce_json_dict

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

    from core.types.json import JSONDict

__all__ = (
    "DIRECT_TOOL_SCHEMA_LIMIT",
    "TOOL_SCHEMA_DIRECT_FIELD",
    "MAX_NATIVE_TOOL_SCHEMAS",
    "TOOL_SCHEMA_SEARCH_DESCRIPTION",
    "TOOL_SCHEMA_SEARCH_NAME",
    "TOOL_SCHEMA_SEARCH_MAX_QUERY_CHARACTERS",
    "TOOL_SCHEMA_SEARCH_PERMITTED_FIELD",
    "build_tool_schema_search_parameters",
    "find_request_tool_schema_names",
    "find_tool_schema_names",
    "referenced_tool_schema_names",
    "build_tool_schema_reference_pattern",
)

TOOL_SCHEMA_SEARCH_NAME = "tool_search"
TOOL_SCHEMA_SEARCH_PERMITTED_FIELD = "_soai_tool_schema_search_permitted"
TOOL_SCHEMA_DIRECT_FIELD = "direct_schema"
TOOL_SCHEMA_SEARCH_DESCRIPTION = (
    "Find enabled tools by exact name or task keywords. Returned tools become callable by their "
    "original names on the next agent request."
)
DIRECT_TOOL_SCHEMA_LIMIT = 20
MAX_NATIVE_TOOL_SCHEMAS = 127
_TOOL_SCHEMA_SEARCH_LIMIT = 5
_REQUEST_STATEMENT_TOOL_LIMIT = 2
_REQUEST_STATEMENT_EDGE_LIMIT = 12
_REQUEST_TOOL_SCHEMA_LIMIT = 12
_REQUEST_STATEMENT_PATTERN_TEXT = r"[.!?;]\s+|[。！？；]|\n+"
_TOOL_SEARCH_KEYWORD_WEIGHT = 4.0
TOOL_SCHEMA_SEARCH_MAX_QUERY_CHARACTERS = 1024
_TOOL_SEARCH_COMMON_TERMS = (
    "a an and are as at be but by can could did do does for from had has have how i if in "
    "into is it its me my of on or our please so some than that the their them then there "
    "these they this those to us was we were what when where which who will with would you "
    "your"
)
_TOOL_COMPANIONS = (
    (
        ("mail_",),
        ("mail_accounts_list", "mail_folders_list", "mail_messages_list", "mail_message_read"),
    ),
    (("calendar_",), ("calendar_accounts_list", "calendar_calendars_list")),
    (
        (
            "browser_autofill_",
            "browser_click",
            "browser_dialog",
            "browser_navigate",
            "browser_press_key",
            "browser_select_option",
            "browser_snapshot",
            "browser_tabs",
            "browser_type",
            "browser_upload_file",
        ),
        (
            *BROWSER_RESEARCH_TOOLS,
            "browser_click",
            "browser_type",
            "browser_dialog",
        ),
    ),
    (("browser_autofill_",), ("vault_login_request",)),
)
_TOOL_SEARCH_KEYWORDS = (
    *TECHNICAL_TOOL_KEYWORDS,
    (
        ("email", "emails"),
        (
            "mail_messages_list",
            "mail_message_read",
            "mail_message_compose",
            "mail_messages_remote_search",
        ),
    ),
    (("inbox", "mailbox"), ("mail_accounts_list", "mail_folders_list", "mail_messages_list")),
    (("attachment", "attachments"), ("mail_attachment_download",)),
    (
        ("appointment", "appointments", "meeting", "meetings", "agenda"),
        ("calendar_events_list", "calendar_event_update"),
    ),
    (("rsvp", "meeting invitation"), ("calendar_invite_respond",)),
    (("spreadsheet", "spreadsheets", "workbook"), ("read_document", "convert_file")),
    (("transcription", "transcribe", "speech to text"), ("read_audio",)),
    (("subtitles", "captions", "tarball", "file format"), ("convert_file",)),
    (
        ("scanned pdf", "text recognition", "optical character recognition"),
        ("read_document",),
    ),
    (("keyframes", "video frames", "video transcript"), ("read_video",)),
    (("text to image", "illustrate", "illustration"), ("generate_image",)),
    (("inpaint", "inpainting", "retouch"), ("edit_image",)),
    (("super resolution", "enlarge image"), ("upscale_image",)),
    (("command line", "cli", "bash", "powershell", "terminal"), ("shell",)),
    (("follow logs", "wait for process"), ("shell_wait",)),
    (("tail logs", "terminal logs"), ("shell_output_read",)),
    (("find in files", "text search", "ripgrep"), ("grep_files",)),
    (("file pattern", "wildcard"), ("glob_files",)),
    (("directory tree", "folder contents"), ("list_dir",)),
    (("cron", "recurring task", "scheduled task"), ("automation_create", "automation_update")),
    (("notification", "notifications", "notify"), ("notify_user",)),
    (("to do list", "todo list", "checklist"), ("todo_write",)),
    (("rag", "semantic search", "vector search"), ("knowledge_search",)),
    (("scrape", "scraping", "web scraping"), ("web_fetch", "browser_snapshot")),
    (("screen capture", "capture webpage"), ("browser_screenshot",)),
    (("developer console", "javascript errors"), ("browser_console",)),
    (("xhrs", "network traffic", "network waterfall"), ("browser_network",)),
    (("forecast", "temperature", "precipitation"), ("weather",)),
    (("feed reader", "syndication"), ("rss_read",)),
    (("checksum", "checksums", "sha256sum"), ("hash",)),
    (("equation", "equations", "arithmetic", "algebra"), ("calculator",)),
    (("word count", "character count", "reading time"), ("text_stats",)),
)


def build_tool_schema_search_parameters() -> JSONDict:
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "query": {
                "type": "string",
                "minLength": 1,
                "maxLength": TOOL_SCHEMA_SEARCH_MAX_QUERY_CHARACTERS,
                "description": "Look up enabled tools missing from the current callable schemas.",
            }
        },
        "required": ["query"],
    }


def _search_terms(text: str) -> list[str]:
    normalized = unicodedata.normalize("NFKC", text).casefold().replace("_", " ")
    return re.findall(r"[^\W_]+", normalized)


def _count_tool_terms(definitions: Mapping[str, JSONDict]) -> dict[str, Counter[str]]:
    documents: dict[str, Counter[str]] = {}
    for name, definition in definitions.items():
        function = coerce_json_dict(definition.get("function")) or {}
        description = function.get("description")
        text = f"{name} {name} {name} {description if isinstance(description, str) else ''}"
        documents[name] = Counter(_search_terms(text))
    return documents


def _count_tool_document_frequencies(documents: Mapping[str, Counter[str]]) -> Counter[str]:
    document_frequencies: Counter[str] = Counter()
    for frequencies in documents.values():
        document_frequencies.update(frequencies.keys())
    return document_frequencies


def find_tool_schema_names(query: str, definitions: Mapping[str, JSONDict]) -> list[str]:
    if query in definitions:
        return [query]
    documents = _count_tool_terms(definitions)
    return _rank_tool_schema_names(
        query,
        documents,
        document_frequencies=_count_tool_document_frequencies(documents),
        limit=_TOOL_SCHEMA_SEARCH_LIMIT,
    )


def find_request_tool_schema_names(request: str, definitions: Mapping[str, JSONDict]) -> list[str]:
    text, signals = extract_request_tool_signals(request)
    names = _match_request_tool_names(text, definitions)
    for prefixes, companions in _TOOL_COMPANIONS:
        if any(name.startswith(prefixes) for name in names):
            names.extend(name for name in companions if name in definitions and name not in names)
    return list(dict.fromkeys(name for name in (*signals, *names) if name in definitions))


def _match_request_tool_names(request: str, definitions: Mapping[str, JSONDict]) -> list[str]:
    documents = _count_tool_terms(definitions)
    document_frequencies = _count_tool_document_frequencies(documents)
    references = build_tool_schema_reference_pattern(name.casefold() for name in definitions)
    names = _rank_tool_schema_names(
        request,
        documents,
        references=references,
        document_frequencies=document_frequencies,
        limit=_TOOL_SCHEMA_SEARCH_LIMIT,
    )
    statements = [
        statement
        for statement in re.split(_REQUEST_STATEMENT_PATTERN_TEXT, request)
        if statement.strip()
    ]
    if len(statements) == 1:
        return names
    for statement in dict.fromkeys(
        statements[:_REQUEST_STATEMENT_EDGE_LIMIT] + statements[-_REQUEST_STATEMENT_EDGE_LIMIT:]
    ):
        statement_names = _rank_tool_schema_names(
            statement,
            documents,
            references=references,
            document_frequencies=document_frequencies,
            limit=_REQUEST_STATEMENT_TOOL_LIMIT,
        )
        names.extend(name for name in statement_names if name not in names)
        if len(names) >= _REQUEST_TOOL_SCHEMA_LIMIT:
            break
    return names[:_REQUEST_TOOL_SCHEMA_LIMIT]


def _rank_tool_schema_names(
    query: str,
    documents: Mapping[str, Counter[str]],
    *,
    document_frequencies: Counter[str],
    limit: int,
    references: re.Pattern[str] | None = None,
) -> list[str]:
    tokens = _search_terms(query)
    normalized_query = f" {' '.join(tokens)} "
    tool_keywords: dict[str, set[str]] = {}
    for keywords, names in _TOOL_SEARCH_KEYWORDS:
        matched_terms = {
            term
            for keyword in keywords
            if f" {keyword} " in normalized_query
            for term in keyword.split()
        }
        if matched_terms:
            for name in names:
                if name not in documents:
                    continue
                if name not in tool_keywords:
                    tool_keywords[name] = set()
                tool_keywords[name].update(matched_terms)
    query_terms = sorted(
        set(tokens).intersection(document_frequencies).difference(_TOOL_SEARCH_COMMON_TERMS.split())
    )
    document_count = len(documents)
    average_length = sum(sum(frequencies.values()) for frequencies in documents.values()) / max(
        1, document_count
    )
    exact = set(references.findall(query)) if references is not None else query.lower()
    scores: list[tuple[float, str]] = []
    for name, frequencies in documents.items():
        length = sum(frequencies.values())
        score = _TOOL_SEARCH_KEYWORD_WEIGHT * len(tool_keywords.get(name, ()))
        for term in query_terms:
            frequency = frequencies[term]
            if not frequency:
                continue
            document_frequency = document_frequencies[term]
            inverse_frequency = math.log(
                1 + (document_count - document_frequency + 0.5) / (document_frequency + 0.5)
            )
            score += (
                inverse_frequency
                * frequency
                * 2.2
                / (frequency + 1.2 * (0.25 + 0.75 * length / max(1, average_length)))
            )
        if (name.casefold() if references is not None else name.lower()) in exact:
            score += 20
        scores.append((score, name))
    return [name for score, name in sorted(scores, reverse=True)[:limit] if score > 0]


def build_tool_schema_reference_pattern(definitions: Iterable[str]) -> re.Pattern[str]:
    names = sorted((re.escape(name) for name in definitions if name), key=len, reverse=True)
    if not names:
        return re.compile(r"(?!)")
    return re.compile(rf"(?<![A-Za-z0-9_-])(?:{'|'.join(names)})(?![A-Za-z0-9_-])")


def referenced_tool_schema_names(text: str, definitions: Mapping[str, JSONDict]) -> list[str]:
    return build_tool_schema_reference_pattern(definitions).findall(text)
