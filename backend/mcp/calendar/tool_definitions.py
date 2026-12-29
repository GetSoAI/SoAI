"""SoAI - Calendar MCP tool definitions [backend/mcp/calendar/tool_definitions.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from mcp.shared.tool_annotations import build_tool_annotation_profiles
from mcp.shared.tool_definitions import build_contact_address_schema, build_tool_definition
from mcp.tools.icons import ICON_CALENDAR

if TYPE_CHECKING:
    from core.types.json import JSONDict, JSONValue

__all__ = ("build_calendar_tool_definitions",)


def build_calendar_tool_definitions() -> dict[str, JSONDict]:
    read_only_annotations, sync_annotations, destructive_annotations = (
        build_tool_annotation_profiles()
    )
    return {
        "calendar_accounts_list": _build_definition(
            title="Calendar Accounts List",
            description="List configured calendar accounts for the authenticated user.",
            properties={},
            required=(),
            annotations=read_only_annotations,
        ),
        "calendar_calendars_list": _build_definition(
            title="Calendar Calendars List",
            description="List cached calendars for one calendar account.",
            properties={
                "account_id": {"type": "string"},
                "limit": {"type": "integer", "minimum": 1},
                "cursor": {"type": "string"},
                "order_by": {"type": "string", "enum": ["name"]},
                "order_direction": {"type": "string", "enum": ["asc", "desc"]},
            },
            required=("account_id",),
            annotations=read_only_annotations,
        ),
        "calendar_account_sync": _build_definition(
            title="Calendar Account Sync",
            description="Discover calendars on the server and refresh the account cache.",
            properties={"account_id": {"type": "string"}},
            required=("account_id",),
            annotations=sync_annotations,
        ),
        "calendar_window_sync": _build_definition(
            title="Calendar Window Sync",
            description=(
                "Fetch and cache events from the server for one calendar and a specified time "
                "range. Supply both bounds in Unix milliseconds."
            ),
            properties={
                "calendar_id": {"type": "string"},
                "window_start_ms": {
                    "type": "integer",
                    "minimum": 0,
                    "description": "Window start in Unix milliseconds.",
                },
                "window_end_ms": {
                    "type": "integer",
                    "minimum": 0,
                    "description": "Window end in Unix milliseconds.",
                },
            },
            required=("calendar_id", "window_start_ms", "window_end_ms"),
            annotations=sync_annotations,
        ),
        "calendar_events_list": _build_definition(
            title="Calendar Events List",
            description=(
                "List cached event occurrences in a calendar, with optional time-range and text "
                "filters. Sync the range with calendar_window_sync when fresh results are needed."
            ),
            properties={
                "calendar_id": {"type": "string"},
                "window_start_ms": {
                    "type": "integer",
                    "minimum": 0,
                    "description": "Window start in Unix milliseconds.",
                },
                "window_end_ms": {
                    "type": "integer",
                    "minimum": 0,
                    "description": "Window end in Unix milliseconds.",
                },
                "limit": {"type": "integer", "minimum": 1},
                "cursor": {"type": "string"},
                "order_by": {"type": "string", "enum": ["start_at_ms", "updated_at_ms", "summary"]},
                "order_direction": {"type": "string", "enum": ["asc", "desc"]},
                "query": {"type": "string"},
                "attendee": {"type": "string"},
                "organizer": {"type": "string"},
            },
            required=("calendar_id",),
            annotations=read_only_annotations,
        ),
        "calendar_event_read": _build_definition(
            title="Calendar Event Read",
            description=(
                "Read a calendar event by ID. Missing iCalendar (ICS) content requires server "
                "access. To continue reading raw_ics, pass next_offset_chars as offset_chars."
            ),
            properties={
                "event_id": {"type": "string"},
                "max_chars": {"type": "integer", "minimum": 1, "default": 50000},
                "offset_chars": {"type": "integer", "minimum": 0, "default": 0},
            },
            required=("event_id",),
            annotations=read_only_annotations,
        ),
        "calendar_event_update": _build_definition(
            title="Calendar Event Update",
            description=(
                "Create, update, or delete an event on a calendar. Create and update take an event "
                "payload. Update and delete need event_id."
            ),
            properties={
                "action": {"type": "string", "enum": ["create", "update", "delete"]},
                "calendar_id": {"type": "string"},
                "event_id": {"type": "string", "description": "Required for update and delete."},
                "event": _event_input_schema(),
            },
            required=("action", "calendar_id"),
            annotations=destructive_annotations,
        ),
        "calendar_invite_respond": _build_definition(
            title="Calendar Invite Respond",
            description=(
                "Accept, tentatively accept, or decline a calendar invitation, optionally with a "
                "comment."
            ),
            properties={
                "event_id": {"type": "string"},
                "action": {"type": "string", "enum": ["accept", "tentative", "decline"]},
                "comment": {"type": "string"},
            },
            required=("event_id", "action"),
            annotations=destructive_annotations,
        ),
    }


def _event_input_schema() -> JSONDict:
    return {
        "type": "object",
        "description": "Create requires summary, start_at_ms and end_at_ms. For update, supply the fields to change.",
        "properties": {
            "summary": {"type": "string", "minLength": 1},
            **{
                field: {"type": ["string", "null"]}
                for field in ("uid", "description", "location", "timezone")
            },
            **{
                field: {"type": "integer", "minimum": 1, "description": "Unix milliseconds."}
                for field in ("start_at_ms", "end_at_ms")
            },
            "all_day": {"type": ["boolean", "null"]},
            "organizer": build_contact_address_schema(nullable=True),
            "attendees": {
                "type": ["array", "null"],
                "description": "Supply an empty array to clear the attendees.",
                "items": {
                    "type": "object",
                    "properties": {
                        "address": build_contact_address_schema(),
                        "role": {"type": ["string", "null"]},
                        "status": {"type": ["string", "null"]},
                        "rsvp": {"type": ["boolean", "null"]},
                    },
                    "required": ["address"],
                },
            },
            "recurrence": {
                "type": ["object", "null"],
                "properties": {
                    "rrule": {"type": ["string", "null"]},
                    "exdates_ms": {
                        "type": ["array", "null"],
                        "items": {"type": "integer", "minimum": 1},
                    },
                },
            },
            "alarms": {
                "type": ["array", "null"],
                "description": "Supply an empty array to clear the alarms.",
                "items": {
                    "type": "object",
                    "properties": {
                        "trigger_minutes_before": {"type": "integer"},
                        "action": {"type": ["string", "null"]},
                        "description": {"type": ["string", "null"]},
                    },
                    "required": ["trigger_minutes_before"],
                },
            },
        },
    }


def _build_definition(
    *,
    title: str,
    description: str,
    properties: dict[str, JSONValue],
    required: tuple[str, ...],
    annotations: dict[str, bool],
) -> JSONDict:
    return build_tool_definition(
        title=title,
        description=description,
        icon_src=ICON_CALENDAR,
        properties=properties,
        required=required,
        annotations=annotations,
    )
