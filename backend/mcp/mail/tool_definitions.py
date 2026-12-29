"""SoAI - Mail MCP tool definitions [backend/mcp/mail/tool_definitions.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from mcp.shared.tool_annotations import build_tool_annotation_profiles
from mcp.shared.tool_definitions import build_contact_address_schema, build_tool_definition
from mcp.tools.icons import ICON_MAIL

if TYPE_CHECKING:
    from core.types.json import JSONDict, JSONValue

__all__ = ("build_mail_tool_definitions",)


def build_mail_tool_definitions() -> dict[str, JSONDict]:
    read_only_annotations, sync_annotations, destructive_annotations = (
        build_tool_annotation_profiles()
    )
    folder_list_properties: dict[str, JSONValue] = {
        "account_id": {"type": "string"},
        "limit": {"type": "integer", "minimum": 1},
        "cursor": {"type": "string"},
        "order_by": {"type": "string", "enum": ["name", "unread_count", "message_count"]},
        "order_direction": {"type": "string", "enum": ["asc", "desc"]},
    }
    message_list_properties: dict[str, JSONValue] = {
        "folder_id": {"type": "string"},
        "limit": {"type": "integer", "minimum": 1},
        "cursor": {"type": "string"},
        "order_by": {
            "type": "string",
            "enum": ["received_at_ms", "sent_at_ms", "subject", "from", "size_bytes"],
        },
        "order_direction": {"type": "string", "enum": ["asc", "desc"]},
        "query": {"type": "string"},
        "thread_id": {"type": "string"},
        "unread": {"type": "boolean"},
        "flagged": {"type": "boolean"},
        "has_attachments": {"type": "boolean"},
        "from": {"type": "string"},
        "to": {"type": "string"},
        "subject": {"type": "string"},
        "since_ms": {"type": "integer"},
        "before_ms": {"type": "integer"},
    }
    return {
        "mail_accounts_list": _build_definition(
            title="Mail Accounts List",
            description="List configured mail accounts for the authenticated user.",
            icon_src=ICON_MAIL,
            properties={},
            required=(),
            annotations=read_only_annotations,
        ),
        "mail_folders_list": _build_definition(
            title="Mail Folders List",
            description="List cached folders for one mail account.",
            icon_src=ICON_MAIL,
            properties=folder_list_properties,
            required=("account_id",),
            annotations=read_only_annotations,
        ),
        "mail_messages_list": _build_definition(
            title="Mail Messages List",
            description="Filter and page through cached messages in one mail folder.",
            icon_src=ICON_MAIL,
            properties=message_list_properties,
            required=("folder_id",),
            annotations=read_only_annotations,
        ),
        "mail_message_read": _build_definition(
            title="Mail Message Read",
            description=(
                "Read a message body or selected part by message ID. A missing cached body or a "
                "requested part needs mail-server access. Pass next_offset_chars as offset_chars to "
                "continue."
            ),
            icon_src=ICON_MAIL,
            properties={
                "message_id": {"type": "string"},
                "part_id": {"type": "string"},
                "max_chars": {"type": "integer", "minimum": 1, "default": 50000},
                "offset_chars": {"type": "integer", "minimum": 0, "default": 0},
            },
            required=("message_id",),
            annotations=read_only_annotations,
        ),
        "mail_attachment_download": _build_definition(
            title="Mail Attachment Download",
            description="Download a mail attachment to SoAI file storage and return its file_id.",
            icon_src=ICON_MAIL,
            properties={"attachment_id": {"type": "string"}},
            required=("attachment_id",),
            annotations=read_only_annotations,
        ),
        "mail_account_sync": _build_definition(
            title="Mail Account Sync",
            description="Refresh the cache for a mail account, optionally targeting one folder.",
            icon_src=ICON_MAIL,
            properties={"account_id": {"type": "string"}, "folder_id": {"type": "string"}},
            required=("account_id",),
            annotations=sync_annotations,
        ),
        "mail_messages_remote_search": _build_definition(
            title="Mail Messages Remote Search",
            description="Run an explicit remote search and import matching summaries into cache.",
            icon_src=ICON_MAIL,
            properties={
                "account_id": {"type": "string"},
                "folder_id": {"type": "string"},
                "limit": {"type": "integer", "minimum": 1},
                "from": {"type": "string"},
                "to": {"type": "string"},
                "subject": {"type": "string"},
                "since_ms": {"type": "integer"},
                "before_ms": {"type": "integer"},
                "text": {"type": "string"},
                "rfc822_message_id": {"type": "string"},
            },
            required=("account_id",),
            annotations=sync_annotations,
        ),
        "mail_folder_backfill": _build_definition(
            title="Mail Folder Backfill",
            description=(
                "Fetch the next batch of older messages from the mail server into a folder’s cache. "
                "Check has_more before requesting another batch."
            ),
            icon_src=ICON_MAIL,
            properties={
                "folder_id": {"type": "string"},
                "batch_limit": {"type": "integer", "minimum": 1},
                "before_ms": {"type": "integer"},
            },
            required=("folder_id",),
            annotations=sync_annotations,
        ),
        "mail_message_compose": _build_definition(
            title="Mail Message Compose",
            description=(
                "Send or save a draft of a new message, reply, reply-all, or forward. Replies and "
                "forwards require base_message_id. New messages and forwards require a to recipient."
            ),
            icon_src=ICON_MAIL,
            properties={
                "account_id": {"type": "string"},
                "mode": {"type": "string", "enum": ["new", "reply", "reply_all", "forward"]},
                "delivery": {"type": "string", "enum": ["send", "save_draft"]},
                "base_message_id": {
                    "type": "string",
                    "description": "Required for reply, reply_all and forward.",
                },
                **{
                    field: {"type": ["array", "null"], "items": build_contact_address_schema()}
                    for field in ("to", "cc", "bcc")
                },
                "subject": {"type": "string"},
                "body_text": {"type": "string"},
                "body_html": {"type": "string"},
                "attachments": {
                    "type": ["array", "null"],
                    "description": (
                        "Use owned file IDs. First call local convert_file with action=register "
                        "and a workspace file_path or Studio studio_task to obtain a file_id."
                    ),
                    "items": {
                        "type": "object",
                        "properties": {"file_id": {"type": "string", "minLength": 1}},
                        "required": ["file_id"],
                    },
                },
            },
            required=("account_id", "mode", "delivery", "subject", "body_text"),
            annotations=destructive_annotations,
        ),
        "mail_message_update": _build_definition(
            title="Mail Message Update",
            description=(
                "Mark a message read or unread, flag, archive, move, copy, delete, or restore it. "
                "Move and copy require destination_folder_id."
            ),
            icon_src=ICON_MAIL,
            properties={
                "message_id": {"type": "string"},
                "action": {
                    "type": "string",
                    "enum": [
                        "mark_read",
                        "mark_unread",
                        "flag",
                        "unflag",
                        "archive",
                        "unarchive",
                        "move",
                        "copy",
                        "delete",
                        "restore",
                    ],
                },
                "destination_folder_id": {
                    "type": "string",
                    "description": "Required for move and copy.",
                },
            },
            required=("message_id", "action"),
            annotations=destructive_annotations,
        ),
        "mail_folder_update": _build_definition(
            title="Mail Folder Update",
            description=(
                "Create, rename, delete, subscribe to, or unsubscribe from an IMAP folder. Create "
                "and rename need folder_name. Changes to an existing folder need folder_id."
            ),
            icon_src=ICON_MAIL,
            properties={
                "account_id": {"type": "string"},
                "action": {
                    "type": "string",
                    "enum": ["create", "rename", "delete", "subscribe", "unsubscribe"],
                },
                "folder_id": {
                    "type": "string",
                    "description": "Required for changes to an existing folder.",
                },
                "folder_name": {"type": "string", "description": "Required for create and rename."},
            },
            required=("account_id", "action"),
            annotations=destructive_annotations,
        ),
    }


def _build_definition(
    *,
    title: str,
    description: str,
    icon_src: str,
    properties: dict[str, JSONValue],
    required: tuple[str, ...],
    annotations: dict[str, bool],
) -> JSONDict:
    return build_tool_definition(
        title=title,
        description=description,
        icon_src=icon_src,
        properties=properties,
        required=required,
        annotations=annotations,
    )
