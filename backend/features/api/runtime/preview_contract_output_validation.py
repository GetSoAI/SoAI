"""SoAI - Semantic validation for strict WebUI preview-contract output [backend/features/api/runtime/preview_contract_output_validation.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from asyncio import timeout
from typing import TYPE_CHECKING

from core.formatting.markdown_code_segments import (
    split_fenced_segments,
    split_inline_code_segments,
)
from core.media_preview.media_preview_classification import (
    MEDIA_TYPE_LINK,
    classify_url_by_extension,
)
from core.preview_contract.preview_contract import (
    PreviewContractOutputValidationResult,
    analyze_preview_contract_syntax,
)
from core.state.access import AccessAction
from core.timing.constants import INTERACTIVE_TIMEOUT_SEC
from features.api.runtime.preview_contract_reference_validation import (
    resolve_file_preview_identity,
    resolve_remote_preview_identity,
)
from features.api.runtime.preview_contract_repair import attempt_preview_contract_repair
from features.api.runtime.preview_contract_scope import (
    ConversationPreviewScope,
    conversation_owner_can_preview_remote_links,
    load_conversation_preview_scope,
)

if TYPE_CHECKING:
    from features.api.runtime.container.types import ApiDependencies

__all__ = ("validate_preview_contract_output",)

_PREVIEW_REFERENCE_MARKER = "[[preview:"


async def validate_preview_contract_output(
    api_dependencies: ApiDependencies,
    *,
    conv_id: str,
    user_id: int,
    assistant_text: str,
    expected_preview_count: int = 1,
    expected_image_count: int = 0,
    expected_workspace_file_count: int = 0,
    expected_workspace_image_count: int = 0,
    allow_plain_urls: bool = False,
    access_actions: frozenset[AccessAction] | None = frozenset(),
) -> PreviewContractOutputValidationResult:
    normalized_text = str(assistant_text or "")
    original_failure = await _validate_preview_contract_text(
        api_dependencies,
        conv_id=conv_id,
        user_id=user_id,
        assistant_text=normalized_text,
        expected_preview_count=expected_preview_count,
        expected_image_count=expected_image_count,
        expected_workspace_file_count=expected_workspace_file_count,
        expected_workspace_image_count=expected_workspace_image_count,
        allow_plain_urls=allow_plain_urls,
        access_actions=access_actions,
    )
    if original_failure is None:
        return PreviewContractOutputValidationResult(
            compliant=True,
            resolved_text=normalized_text,
            retry_detail=None,
            reason_code=None,
            repair_attempted=False,
            repair_succeeded=False,
        )
    repair_result = attempt_preview_contract_repair(
        normalized_text, allow_plain_urls=allow_plain_urls
    )
    if repair_result.changed:
        repaired_failure = await _validate_preview_contract_text(
            api_dependencies,
            conv_id=conv_id,
            user_id=user_id,
            assistant_text=repair_result.text,
            expected_preview_count=expected_preview_count,
            expected_image_count=expected_image_count,
            expected_workspace_file_count=expected_workspace_file_count,
            expected_workspace_image_count=expected_workspace_image_count,
            allow_plain_urls=allow_plain_urls,
            access_actions=access_actions,
        )
        if repaired_failure is None:
            return PreviewContractOutputValidationResult(
                compliant=True,
                resolved_text=repair_result.text,
                retry_detail=None,
                reason_code=original_failure[0],
                repair_attempted=True,
                repair_succeeded=True,
            )
        return PreviewContractOutputValidationResult(
            compliant=False,
            resolved_text=normalized_text,
            retry_detail=repaired_failure[1],
            reason_code=repaired_failure[0],
            repair_attempted=True,
            repair_succeeded=False,
        )
    return PreviewContractOutputValidationResult(
        compliant=False,
        resolved_text=normalized_text,
        retry_detail=original_failure[1],
        reason_code=original_failure[0],
        repair_attempted=False,
        repair_succeeded=False,
    )


async def _validate_preview_contract_text(
    api_dependencies: ApiDependencies,
    *,
    conv_id: str,
    user_id: int,
    assistant_text: str,
    expected_preview_count: int,
    expected_image_count: int,
    expected_workspace_file_count: int,
    expected_workspace_image_count: int,
    allow_plain_urls: bool,
    access_actions: frozenset[AccessAction] | None,
) -> tuple[str, str] | None:
    if _contains_preview_reference_marker_in_protected_segments(assistant_text):
        return (
            "noncanonical_reference_syntax",
            "Do not place preview references inside fenced code blocks, inline code spans, or tool calls.",
        )
    syntax = analyze_preview_contract_syntax(assistant_text, allow_plain_urls=allow_plain_urls)
    if not syntax.compliant:
        if (
            syntax.reason_code == "missing_preview_reference"
            and not _contains_inline_preview_marker(assistant_text)
        ):
            return (
                "missing_preview_reference",
                "Provide at least one canonical preview reference in the assistant response body.",
            )
        return (
            "noncanonical_reference_syntax",
            "Use only canonical [[preview:<type>:<target>]] references in the assistant response body.",
        )
    scope: ConversationPreviewScope | None = None
    identities: set[tuple[str, str]] = set()
    remote_image_count = 0
    unclassified_links: list[str] = []
    workspace_images: set[str] = set()
    workspace_files: set[str] = set()
    require_metadata = bool(
        expected_image_count or expected_workspace_file_count or expected_workspace_image_count
    )
    for reference in syntax.references:
        if reference.type == "remote_url":
            remote_identity = resolve_remote_preview_identity(reference.target)
            if isinstance(remote_identity, tuple):
                return remote_identity
            identity = ("remote_url", remote_identity)
            if identity in identities:
                continue
            identities.add(identity)
            if expected_image_count > expected_workspace_image_count:
                media_type, _ = classify_url_by_extension(remote_identity)
                if media_type == "image":
                    remote_image_count += 1
                elif media_type == MEDIA_TYPE_LINK:
                    unclassified_links.append(remote_identity)
            continue
        if scope is None:
            scope = await load_conversation_preview_scope(
                api_dependencies, conv_id=conv_id, user_id=user_id
            )
            if scope is None:
                return (
                    "absolute_path_preview_scope_unavailable",
                    "File preview references are unavailable for this conversation.",
                )
        file_identity = await resolve_file_preview_identity(
            scope,
            reference_type=reference.type,
            target=reference.target,
            require_metadata=require_metadata,
        )
        if isinstance(file_identity, tuple):
            return file_identity
        identities.add(("workspace", file_identity.path))
        if file_identity.type in {"file", "image"}:
            workspace_files.add(file_identity.path)
        if file_identity.type == "image":
            workspace_images.add(file_identity.path)
    if len(identities) < expected_preview_count:
        count = len(identities)
        reference_label = "reference" if count == 1 else "references"
        return (
            "missing_preview_reference",
            f"The request asked for {expected_preview_count} preview cards, but the response provided only {count} valid distinct preview {reference_label}.",
        )
    if len(workspace_images) < expected_workspace_image_count:
        return (
            "missing_preview_reference",
            f"Provide {expected_workspace_image_count} distinct workspace image previews as requested.",
        )
    spare_workspace_files = len(workspace_files) - expected_workspace_file_count
    usable_workspace_images = min(len(workspace_images), spare_workspace_files)
    needed_remote_images = expected_image_count - remote_image_count - usable_workspace_images
    if (
        unclassified_links
        and needed_remote_images > 0
        and spare_workspace_files >= expected_workspace_image_count
        and (
            AccessAction.WEB_SEARCH in access_actions
            if access_actions is not None
            else await conversation_owner_can_preview_remote_links(api_dependencies, user_id)
        )
    ):
        try:
            async with timeout(INTERACTIVE_TIMEOUT_SEC):
                for url in unclassified_links:
                    if await api_dependencies.webui_manager.link_previews.probe_link_image(
                        api_dependencies.http_client, api_dependencies.runtime_flags, url
                    ):
                        remote_image_count += 1
                        needed_remote_images -= 1
                        if needed_remote_images == 0:
                            break
        except TimeoutError:
            return (
                "missing_preview_reference",
                "Remote image verification timed out. Provide reachable image preview URLs.",
            )
    required_workspace_images = max(
        expected_workspace_image_count, expected_image_count - remote_image_count
    )
    if len(workspace_images) < required_workspace_images:
        return (
            "missing_preview_reference",
            f"Provide {expected_image_count} distinct image previews as requested.",
        )
    if len(workspace_files) - required_workspace_images < expected_workspace_file_count:
        return (
            "missing_preview_reference",
            f"Provide {expected_workspace_file_count} distinct workspace file previews as requested.",
        )
    return None


def _contains_preview_reference_marker_in_protected_segments(assistant_text: str) -> bool:
    normalized = str(assistant_text or "")
    if not normalized or _PREVIEW_REFERENCE_MARKER not in normalized:
        return False
    if _contains_preview_reference_marker_in_tool_calls(normalized):
        return True
    return any(
        protected_fence and _PREVIEW_REFERENCE_MARKER in segment
        for protected_fence, segment in split_fenced_segments(normalized)
    )


def _contains_inline_preview_marker(text: str) -> bool:
    return any(
        protected_inline and _PREVIEW_REFERENCE_MARKER in segment
        for protected_inline, segment in split_inline_code_segments(text)
    )


def _contains_preview_reference_marker_in_tool_calls(text: str) -> bool:
    if not text:
        return False
    lowered = text.lower()
    open_tag = "<tool_call"
    close_tag = "</tool_call>"
    start_index = 0
    while True:
        open_index = lowered.find(open_tag, start_index)
        if open_index == -1:
            break
        header_end = lowered.find(">", open_index)
        if header_end == -1:
            break
        header = text[open_index : header_end + 1]
        if _PREVIEW_REFERENCE_MARKER in header:
            return True
        close_index = lowered.find(close_tag, header_end + 1)
        if close_index == -1:
            segment = text[open_index:]
            return _PREVIEW_REFERENCE_MARKER in segment
        segment = text[open_index : close_index + len(close_tag)]
        if _PREVIEW_REFERENCE_MARKER in segment:
            return True
        start_index = close_index + len(close_tag)
    open_tag = "<tool_calls_preview_json>"
    close_tag = "</tool_calls_preview_json>"
    start_index = 0
    while True:
        open_index = lowered.find(open_tag, start_index)
        if open_index == -1:
            break
        close_index = lowered.find(close_tag, open_index + len(open_tag))
        segment = (
            text[open_index : open_index + len(open_tag)]
            if close_index == -1
            else text[open_index : close_index + len(close_tag)]
        )
        if close_index == -1:
            segment = text[open_index:]
            return _PREVIEW_REFERENCE_MARKER in segment
        if _PREVIEW_REFERENCE_MARKER in segment:
            return True
        start_index = close_index + len(close_tag)
    return False
