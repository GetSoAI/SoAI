"""SoAI - Conversation PDF export render task [backend/features/api/routes/webui/conversation_pdf_export_rendering.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import os
from collections.abc import Iterator
from dataclasses import replace
from functools import partial
from threading import Event
from typing import TYPE_CHECKING

from core.browser.html_pdf_renderer import (
    HtmlPdfRenderRequest,
    render_html_file_to_pdf,
    require_pdf_browser_ready,
)
from core.browser.html_pdf_templates import (
    build_pdf_footer_template,
    build_pdf_header_template,
)
from core.browser.pdf_document_merge import merge_pdf_documents, require_readable_pdf
from core.browser.pdf_font_manifest import resolve_pdf_font_cache_root
from core.browser.pdf_font_staging import stage_pdf_fonts
from core.browser.pdf_font_text import collect_pdf_visible_text
from core.concurrency.cancellation import check_cancellation_deadline
from core.concurrency.deadlines import MonotonicDeadline, deadline_after
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.files.content_hashing import hash_file_content
from core.files.conversion_staging import open_incremental_conversion_output
from core.files.locking import async_guarded_file_lock
from core.files.operations import secure_filename
from core.files.staged_transfer import STAGED_TRANSFER_CHUNK_SIZE
from core.files.temp_directory_scope import scoped_temp_directory
from core.filesystem.open_files import open_text
from core.hardware.reserved_writes import write_incrementally_reserved_bytes
from core.tasks.progress_reporting import report_progress_without_status_change
from features.api.routes.webui.conversation_pdf_export_snapshot import (
    validate_conversation_pdf_export_snapshot,
)
from features.conversation_export.artifacts import (
    cleanup_conversation_pdf_intermediate_artifacts,
)

if TYPE_CHECKING:
    from core.tasks.protocols import TaskRegistryProtocol
    from core.types.json import JSONValue
    from features.api.routes.webui.conversation_pdf_export_metadata import (
        ConversationPdfExportMetadata,
    )
    from features.api.routes.webui.conversation_pdf_export_staging import (
        ConversationPdfStagedUpload,
    )
    from features.api.runtime.context import ApiContext
    from features.conversation_export.artifacts import ConversationPdfArtifactPaths
    from features.conversation_export.settings import ConversationPdfExportSettings

__all__ = ("render_conversation_pdf_artifact",)

_FILENAME_MAX_STEM_LENGTH = 80


def _resolve_export_filename(title: str) -> str:
    stem = secure_filename(title).strip("._")
    if len(stem) > _FILENAME_MAX_STEM_LENGTH:
        stem = stem[:_FILENAME_MAX_STEM_LENGTH].strip("._")
    if not stem:
        stem = "conversation"
    return f"{stem}.pdf"


async def _render_pdf_stage(
    request: HtmlPdfRenderRequest,
    *,
    api_context: ApiContext,
    settings: ConversationPdfExportSettings,
    directory: str,
    deadline: MonotonicDeadline,
) -> str:
    pool = api_context.dependencies.file_content_pool
    async with open_incremental_conversion_output(
        directory,
        ".pdf",
        maximum_bytes=settings.max_pdf_bytes,
        storage=api_context.dependencies.storage_manager,
        pool=pool,
        deadline=deadline,
        operation="webui.conversation_pdf_export.render_pdf",
    ) as (output, path):
        await render_html_file_to_pdf(
            replace(request, timeout_sec=deadline.remaining_seconds()),
            playwright_sessions=api_context.dependencies.playwright_sessions,
            output_sink=output.write,
            pool=pool,
        )
        await output.verify_size()
    return path


async def _merge_and_measure(
    *,
    api_context: ApiContext,
    settings: ConversationPdfExportSettings,
    paths: ConversationPdfArtifactPaths,
    cover_pdf: str,
    body_pdf: str,
    deadline: MonotonicDeadline,
) -> tuple[int, str]:
    pool = api_context.dependencies.file_content_pool
    stopped = Event()
    await run_joined_thread_call(
        partial(
            merge_pdf_documents,
            cover_pdf=cover_pdf,
            body_pdf=body_pdf,
            output_path=paths.pdf_path,
            maximum_bytes=settings.max_pdf_bytes,
            write_bytes=partial(
                write_incrementally_reserved_bytes,
                storage=api_context.dependencies.storage_manager,
                directory=paths.task_dir,
                operation="webui.conversation_pdf_export.write_pdf",
            ),
            deadline=deadline,
            stopped=stopped,
        ),
        task_name="merge-conversation-pdf",
        pool=pool,
        admission_deadline=deadline,
        on_cancel=stopped.set,
        retain_resources_until_complete=True,
        preserve_cancellation_requests=True,
    )
    await run_joined_thread_call(
        partial(require_readable_pdf, paths.pdf_path, deadline, stopped=stopped),
        task_name="verify-conversation-pdf",
        on_cancel=stopped.set,
        pool=pool,
        admission_deadline=deadline,
        retain_resources_until_complete=True,
        preserve_cancellation_requests=True,
    )
    measured = await run_joined_thread_call(
        partial(
            hash_file_content,
            paths.pdf_path,
            deadline=deadline,
            maximum_bytes=settings.max_pdf_bytes,
        ),
        task_name="measure-conversation-pdf",
        pool=pool,
        admission_deadline=deadline,
        retain_resources_until_complete=True,
        preserve_cancellation_requests=True,
    )
    return measured.size_bytes, measured.sha256_hex


def _stage_export_fonts(
    staged: ConversationPdfStagedUpload,
    metadata: ConversationPdfExportMetadata,
    font_cache_dir: str,
    css_path: str,
    deadline: MonotonicDeadline,
    stopped: Event,
) -> None:
    check_stopped = partial(
        check_cancellation_deadline, stopped, deadline, operation="pdf-font-staging"
    )

    def read_chunks(path: str) -> Iterator[str]:
        with open_text(path, mode="r", encoding="utf-8", errors="strict") as handle:
            for chunk in iter(partial(handle.read, STAGED_TRANSFER_CHUNK_SIZE), ""):
                check_stopped()
                yield chunk

    characters = set(metadata.title + metadata.export_date)
    for path in (staged.html_path, staged.cover_html_path):
        collect_pdf_visible_text(read_chunks(path), characters.update)
    stage_pdf_fonts(
        text=characters, cache_dir=font_cache_dir, css_path=css_path, check_stopped=check_stopped
    )


async def render_conversation_pdf_artifact(
    *,
    api_context: ApiContext,
    registry: TaskRegistryProtocol,
    task_id: str,
    settings: ConversationPdfExportSettings,
    paths: ConversationPdfArtifactPaths,
    metadata: ConversationPdfExportMetadata,
    staged: ConversationPdfStagedUpload,
    user_id: int,
) -> dict[str, JSONValue]:
    await report_progress_without_status_change(registry, task_id, 20, status_message="Waiting")
    render_lock_path = os.path.join(settings.temp_dir, "conversation-pdf-render.lock")
    pool = api_context.dependencies.file_content_pool
    worker_deadline = deadline_after(settings.worker_timeout_sec)

    def stage_deadline() -> MonotonicDeadline:
        return min(
            worker_deadline,
            deadline_after(settings.render_timeout_sec),
            key=lambda deadline: deadline.deadline_monotonic,
        )

    async with (
        asyncio.timeout_at(worker_deadline.deadline_monotonic),
        async_guarded_file_lock(render_lock_path, timeout=float(settings.render_lock_timeout_sec)),
        scoped_temp_directory(
            directory=paths.task_dir,
            prefix="pdf-render-",
            operation_label="conversation-pdf-render",
            pool=pool,
            deadline=worker_deadline,
        ) as directory,
    ):
        await require_pdf_browser_ready()
        await validate_conversation_pdf_export_snapshot(
            api_context=api_context,
            user_id=user_id,
            metadata=metadata,
        )
        await report_progress_without_status_change(
            registry,
            task_id,
            35,
            status_message="Rendering",
        )
        font_cache_dir = resolve_pdf_font_cache_root()
        font_deadline = stage_deadline()
        font_stopped = Event()
        async with asyncio.timeout_at(font_deadline.deadline_monotonic):
            await run_joined_thread_call(
                _stage_export_fonts,
                staged,
                metadata,
                font_cache_dir,
                paths.font_css_path,
                font_deadline,
                font_stopped,
                on_cancel=font_stopped.set,
                task_name="stage-conversation-pdf-fonts",
                pool=pool,
                admission_deadline=font_deadline,
                retain_resources_until_complete=True,
                preserve_cancellation_requests=True,
            )
        await report_progress_without_status_change(
            registry,
            task_id,
            40,
            status_message="Rendering cover",
        )
        cover_pdf = await _render_pdf_stage(
            HtmlPdfRenderRequest(
                html_path=staged.cover_html_path,
                stylesheet_path=paths.font_css_path,
                asset_root=font_cache_dir,
                header_template="",
                footer_template="",
                timeout_sec=settings.render_timeout_sec,
            ),
            api_context=api_context,
            settings=settings,
            directory=directory,
            deadline=stage_deadline(),
        )
        await report_progress_without_status_change(
            registry,
            task_id,
            50,
            status_message="Rendering conversation",
        )
        body_pdf = await _render_pdf_stage(
            HtmlPdfRenderRequest(
                html_path=staged.html_path,
                stylesheet_path=paths.font_css_path,
                asset_root=font_cache_dir,
                header_template=build_pdf_header_template(
                    title=metadata.title,
                    logo_data_uri=metadata.small_logo_data_uri,
                ),
                footer_template=build_pdf_footer_template(
                    note_label=metadata.footer_note_label,
                    pages_label=metadata.footer_pages_label,
                    export_date=metadata.export_date,
                ),
                timeout_sec=settings.render_timeout_sec,
            ),
            api_context=api_context,
            settings=settings,
            directory=directory,
            deadline=stage_deadline(),
        )
        await report_progress_without_status_change(registry, task_id, 70, status_message="Merging")
        await report_progress_without_status_change(registry, task_id, 85, status_message="Writing")
        pdf_size_bytes, digest = await _merge_and_measure(
            api_context=api_context,
            settings=settings,
            paths=paths,
            cover_pdf=cover_pdf,
            body_pdf=body_pdf,
            deadline=stage_deadline(),
        )
        cleanup_conversation_pdf_intermediate_artifacts(paths)
        await validate_conversation_pdf_export_snapshot(
            api_context=api_context,
            user_id=user_id,
            metadata=metadata,
        )
        return {
            "download_url": f"/api/v1/webui/conversations/export/pdf/{task_id}/download",
            **(
                {
                    "people_thread_id": metadata.conversation_id,
                    "people_snapshot": metadata.people_snapshot,
                }
                if metadata.people_snapshot is not None
                else {}
            ),
            "filename": _resolve_export_filename(metadata.title),
            "pdf_path": paths.pdf_path,
            "html_size_bytes": staged.html_size_bytes,
            "pdf_size_bytes": pdf_size_bytes,
            "sha256": digest,
        }
