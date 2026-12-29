"""SoAI - Execute a conversion through verified workspace publication [backend/files/conversion_service.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import os
from contextlib import nullcontext
from dataclasses import replace
from typing import TYPE_CHECKING

from core.concurrency.cancellation import CancellationToken, TaskCancelledError
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.errors.exception_logging import log_handled_exception
from core.errors.exceptions import SoAITimeoutError, StateError, ValidationError
from core.errors.public_projection import project_public_exception
from core.errors.unexpected_exceptions import TERMINAL_RUNTIME_EXCEPTIONS
from core.files.commit_receipt import FileCleanupIncompleteError, FilePublicationUncertainError
from core.filesystem.operation_errors import build_filesystem_operation_error
from core.logging.trace import get_logger
from core.tasks.cancellation_ids import build_child_cancellation_id
from core.tasks.enums import TaskStatus
from core.tasks.type_catalog import TASK_OWNER_FILE_EXPLORER_CONVERT
from core.tool_calls.visibility import should_persist_visible_tool_call_rows
from core.workspaces.user_workspace_path import user_workspace_gate
from files.conversion_arguments import ConversionArguments, parse_conversion_arguments
from files.conversion_dispatch import ConversionWork, prepare_conversion
from files.conversion_formats import capability_targets, source_conversion_targets
from files.conversion_options import describe_conversion_losses
from files.conversion_output import (
    capture_conversion_destination,
    capture_conversion_publication,
    conversion_task_id,
    create_conversion_job_directory,
    notify_saved_conversion,
    publish_conversion,
    retire_conversion_job,
)
from files.conversion_registration import register_file
from files.conversion_task import (
    await_conversion_job,
    begin_conversion_publication,
    bind_conversion_tool,
    create_conversion_task,
    settle_conversion_task,
)
from files.dependencies import FileConversionServiceDependencies
from files.handlers.upload import new_upload_file_id

if TYPE_CHECKING:
    from core.concurrency.deadlines import MonotonicDeadline
    from core.concurrency.protocols import CancellationTokenProtocol
    from core.files.file_identity import FileIdentity
    from core.files.protocols_explorer import FileSystemRootScopeProtocol
    from core.runtime.request_context import RequestContext
    from core.studio.artifact_refresh import StudioArtifactSnapshot
    from core.tool_calls.current_tool_call import CurrentToolCallIdentity
    from core.types.json import JSONDict

__all__ = ("FileConversionService",)

LOGGER_NAME = "SoAI.files.conversion_service"
OPERATION = "files.convert.cleanup"


class FileConversionService:
    __slots__ = ("_deps",)

    def __init__(self, deps: FileConversionServiceDependencies) -> None:
        self._deps = deps

    async def execute(
        self,
        arguments: JSONDict | StudioArtifactSnapshot,
        *,
        workspace: str,
        caller: CurrentToolCallIdentity,
        context: RequestContext,
        deadline: MonotonicDeadline,
    ) -> JSONDict:
        try:
            command = parse_conversion_arguments(arguments, workspace=workspace)
        except ValidationError as exception:
            if exception.details is None and exception.public_message is None:
                exception.public_message = exception.message
            raise
        if command.action == "inspect" and command.file_path is None and command.file_id is None:
            return {
                "status": "inspected",
                "targets": {
                    source: list(targets) for source, targets in capability_targets().items()
                },
            }
        scope, identity, revision = await self._deps.inputs.capture_workspace(
            self._deps.explorer, workspace, caller.user_id, deadline
        )
        if command.action in ("convert", "register"):
            task_id = conversion_task_id(caller.user_id, caller.storage_call_id)
            return await await_conversion_job(
                self._owned_conversion(
                    command, scope, identity, revision, caller, context, deadline, task_id
                ),
                self._deps.registry,
                task_id,
            )
        cancellation = CancellationToken(
            context.cancellation_id, owner=TASK_OWNER_FILE_EXPLORER_CONVERT
        )
        async with asyncio.timeout_at(deadline.deadline_monotonic):
            return await self._run(
                command, scope, identity, revision, context, deadline, cancellation, None
            )

    async def _owned_conversion(
        self,
        command: ConversionArguments,
        scope: FileSystemRootScopeProtocol,
        identity: FileIdentity,
        revision: int,
        caller: CurrentToolCallIdentity,
        context: RequestContext,
        deadline: MonotonicDeadline,
        task_id: str,
    ) -> JSONDict:
        cancellation_id = build_child_cancellation_id(context.cancellation_id, task_id)
        registry = self._deps.registry
        pool = self._deps.inputs.pool
        storage_id = caller.storage_call_id
        scratch = self._deps.documents.staging.scratch_directory
        job_directory = os.path.join(scratch, task_id)
        current_task = asyncio.current_task()
        if current_task is None:
            raise StateError("File conversion requires a running request task.")
        file_id = new_upload_file_id() if command.action == "register" else None
        task = await create_conversion_task(
            registry, task_id, caller.user_id, cancellation_id, storage_id, file_id
        )
        remove_stage = False
        try:
            if should_persist_visible_tool_call_rows(context):
                await bind_conversion_tool(self._deps.database_tool_calls, task_id, storage_id)
            cancellation = await self._deps.binder.bind_task(
                cancellation_id, current_task, owner=TASK_OWNER_FILE_EXPLORER_CONVERT
            )
            cancellation.raise_if_cancelled()
            await run_joined_thread_call(
                create_conversion_job_directory,
                scratch,
                task_id,
                deadline,
                task_name="conversion-job-directory",
                pool=pool,
                admission_deadline=deadline,
                retain_resources_until_complete=True,
            )
            async with asyncio.timeout_at(deadline.deadline_monotonic):
                result = await self._run(
                    command,
                    scope,
                    identity,
                    revision,
                    context,
                    deadline,
                    cancellation,
                    job_directory,
                    file_id,
                )
        except (asyncio.CancelledError, TaskCancelledError):
            cancelled: JSONDict = {"status": "cancelled"}
            await settle_conversion_task(
                registry,
                self._deps.database_tool_calls,
                task,
                TaskStatus.CANCELLED,
                result=cancelled,
                storage_call_id=storage_id,
            )
            remove_stage = True
            return cancelled
        except TERMINAL_RUNTIME_EXCEPTIONS as exception:
            failure = (
                SoAITimeoutError("File conversion exceeded its deadline.")
                if isinstance(exception, TimeoutError)
                else exception
            )
            error = project_public_exception(failure, trace_id=context.trace_id)
            await settle_conversion_task(
                registry,
                self._deps.database_tool_calls,
                task,
                TaskStatus.FAILED,
                result={"error": error.message, "code": error.code, "trace_id": error.trace_id},
                storage_call_id=storage_id,
                public_error=error,
            )
            remove_stage = not isinstance(
                failure, FileCleanupIncompleteError | FilePublicationUncertainError
            )
            if failure is not exception:
                raise failure from exception
            raise
        else:
            await settle_conversion_task(
                registry,
                self._deps.database_tool_calls,
                task,
                TaskStatus.COMPLETED,
                result=result,
                storage_call_id=storage_id,
            )
            remove_stage = True
            await notify_saved_conversion(self._deps.explorer, scope, result)
            return result
        finally:
            if remove_stage:
                await retire_conversion_job(job_directory, registry, pool, deadline=deadline)

    async def _run(
        self,
        command: ConversionArguments,
        scope: FileSystemRootScopeProtocol,
        identity: FileIdentity,
        revision: int,
        context: RequestContext,
        deadline: MonotonicDeadline,
        cancellation: CancellationTokenProtocol,
        job_directory: str | None,
        registration_file_id: str | None = None,
    ) -> JSONDict:
        result: JSONDict | None = None
        try:
            input_scope = self._deps.inputs.open(
                command,
                scope=scope,
                user_id=context.user_id,
                deadline=deadline,
                cancellation=cancellation,
            )
            if registration_file_id is not None and job_directory is not None:
                async with (
                    nullcontext(command.studio_artifact)
                    if command.studio_artifact is not None
                    else input_scope
                ) as registration_source:
                    result = await register_file(
                        self._deps,
                        registration_source,
                        scope,
                        identity,
                        revision,
                        context.user_id,
                        deadline,
                        cancellation,
                        job_directory,
                        registration_file_id,
                    )
                    return result
            async with input_scope as source:
                if command.action == "inspect":
                    await source.media.verify(deadline)
                    return {
                        "status": "inspected",
                        "source_format": source.format,
                        "content_type": source.content_type,
                        "size_bytes": source.media.identity.size,
                        "targets": list(source_conversion_targets(source.format)),
                    }
                pair, destination = command.resolve_output(
                    source.name, source.format, source.relative_path
                )
                accepted = await run_joined_thread_call(
                    capture_conversion_destination,
                    self._deps.explorer,
                    scope,
                    identity,
                    destination,
                    deadline,
                    cancellation,
                    task_name="conversion-destination",
                    pool=self._deps.inputs.pool,
                    admission_deadline=deadline,
                    retain_resources_until_complete=True,
                )
                if command.action == "plan":
                    await source.media.verify(deadline)
                    return {
                        "status": "planned",
                        "file_path": destination.removeprefix("/"),
                        "source_format": pair.source,
                        "target_format": pair.target,
                        "possible_losses": describe_conversion_losses(pair),
                    }
                if job_directory is None:
                    raise StateError("File conversion has no owned staging directory.")
                staging = replace(
                    self._deps.documents.staging,
                    scratch_directory=job_directory,
                    retain_workspace=True,
                )
                work = ConversionWork(
                    source.media,
                    source.name,
                    source.content_type,
                    pair,
                    command.options,
                    cancellation,
                    deadline,
                    context,
                    staging,
                    replace(self._deps.documents, staging=staging),
                )
                async with prepare_conversion(work) as converted:
                    await source.media.verify(deadline)
                    publication = await capture_conversion_publication(
                        converted,
                        accepted,
                        job_directory,
                        self._deps.inputs.pool,
                        deadline,
                        cancellation,
                    )
                    async with user_workspace_gate(
                        self._deps.workspace_locks, context.user_id, deadline
                    ):
                        await self._deps.inputs.require_workspace(
                            scope.root_path, context.user_id, deadline, expected_revision=revision
                        )
                        await begin_conversion_publication(
                            self._deps.registry, os.path.basename(job_directory)
                        )
                        receipt = await publish_conversion(
                            self._deps.explorer,
                            self._deps.inputs.pool,
                            scope,
                            publication,
                            deadline,
                            cancellation,
                        )
                        result = publication.result(receipt)
                    return result
        except asyncio.CancelledError:
            if result is None:
                raise
            return result
        except TERMINAL_RUNTIME_EXCEPTIONS as exception:
            if result is not None:
                log_handled_exception(
                    get_logger(LOGGER_NAME),
                    exception,
                    operation=OPERATION,
                    message="Conversion cleanup failed after verified publication.",
                    level="warning",
                )
                return result
            if isinstance(exception, TimeoutError):
                raise SoAITimeoutError("File conversion exceeded its deadline.") from exception
            if isinstance(exception, OSError):
                raise build_filesystem_operation_error(exception) from exception
            raise
